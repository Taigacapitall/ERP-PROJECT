//! J6 : jeton falsifié, expiré, autre appareil, révoqué, grâce, horloge, file en lecture seule.

use base64::{engine::general_purpose::{STANDARD, URL_SAFE_NO_PAD}, Engine};
use ed25519_dalek::{Signer, SigningKey, VerifyingKey};
use vorpal_desktop::licence::{self, State};

const NOW: i64 = 1_800_000_000;

fn keys() -> (SigningKey, VerifyingKey) {
    let private = SigningKey::from_bytes(&[9; 32]);
    let public = private.verifying_key();
    (private, public)
}

fn token(private: &SigningKey, device: &str, status: &str, exp: i64) -> String {
    let claims = serde_json::json!({"v":1,"ent":"e","dev":device,"iat":NOW,"exp":exp,"statut":status,"modules":["ventes"]});
    let body = URL_SAFE_NO_PAD.encode(claims.to_string());
    let signature = URL_SAFE_NO_PAD.encode(private.sign(body.as_bytes()).to_bytes());
    format!("{body}.{signature}")
}

fn state(token: String) -> State {
    State { device: "poste".into(), token: Some(token), last_seen: NOW, suspended: false }
}

fn reason(state: &State, now: i64) -> &'static str {
    licence::evaluate(state, Some(&keys().1), now).reason
}

#[test]
fn jeton_valide_puis_expire() {
    let good = state(token(&keys().0, "poste", "ok", NOW + 100));
    assert_eq!(reason(&good, NOW + 1), "ok");
    assert_eq!(reason(&good, NOW + 100), "expire");
    assert!(!licence::evaluate(&good, Some(&keys().1), NOW + 100).write);
}

#[test]
fn jeton_falsifie_ou_d_une_autre_cle_refuse() {
    let (private, _) = keys();
    let other = SigningKey::from_bytes(&[1; 32]);
    let good = token(&private, "poste", "ok", NOW + 100);
    let longer = token(&private, "poste", "ok", NOW + 999_999);
    let spliced = format!("{}.{}", longer.split('.').next().unwrap(), good.split('.').nth(1).unwrap());
    for bad in [spliced, token(&other, "poste", "ok", NOW + 100), "abc".into(), String::new()] {
        assert_eq!(reason(&state(bad), NOW), "invalide");
    }
}

#[test]
fn autre_appareil_revoque_grace_et_suspension() {
    let (private, public) = keys();
    assert_eq!(reason(&state(token(&private, "autre", "ok", NOW + 100)), NOW), "appareil");
    assert_eq!(reason(&state(token(&private, "poste", "revoque", NOW + 100)), NOW), "revoque");
    assert_eq!(reason(&state(token(&private, "poste", "lecture_seule", NOW + 100)), NOW), "lecture_seule");
    let mut suspended = state(token(&private, "poste", "ok", NOW + 100));
    suspended.suspended = true;
    assert_eq!(reason(&suspended, NOW), "suspendu");
    assert!(licence::accept(&mut suspended, &token(&private, "poste", "ok", NOW + 100), &public));
    assert_eq!(reason(&suspended, NOW), "ok");
    assert!(!licence::accept(&mut suspended, &token(&private, "autre", "ok", NOW + 100), &public));
}

#[test]
fn horloge_reculee_detectee_et_cle_absente_fermee() {
    let mut seen = state(token(&keys().0, "poste", "ok", NOW + 10_000));
    seen.last_seen = NOW + 5_000;
    assert_eq!(reason(&seen, NOW + 1_000), "horloge");
    assert_eq!(reason(&seen, NOW + 4_900), "ok");
    assert_eq!(licence::evaluate(&seen, None, NOW).reason, "cle_absente");
    assert!(licence::public_key(None).is_none());
    assert!(licence::public_key(Some("pas-une-cle")).is_none());
    assert!(licence::public_key(Some(&STANDARD.encode(keys().1.to_bytes()))).is_some());
}

#[test]
fn lecture_seule_lectures_et_authentification_seulement() {
    let status = licence::evaluate(&State::default(), Some(&keys().1), NOW);
    assert!(licence::request_allowed("GET", "/api/v1/ventes/invoices/export", &status));
    assert!(licence::request_allowed("POST", "/api/v1/auth/login", &status));
    for path in ["/api/v1/ventes/customers", "/api/v1/auth/../users", "/api/v1/auth/%2e%2e/users", "/api/v1/users?x=/api/v1/auth/"] {
        assert!(!licence::request_allowed("POST", path, &status), "{path}");
    }
}

#[test]
fn file_en_lecture_seule_conservee_sans_ajout() {
    let one = r#"{"operations":[{"entityId":"a","attempts":0}]}"#;
    let retried = r#"{"operations":[{"entityId":"a","attempts":1}]}"#;
    let two = r#"{"operations":[{"entityId":"a"},{"entityId":"b"}]}"#;
    assert!(!licence::adds_operations(Some(one), Some(retried)));
    assert!(!licence::adds_operations(Some(one), None));
    assert!(licence::adds_operations(Some(one), Some(two)));
    assert!(licence::adds_operations(None, Some(one)));
}

#[tokio::test]
async fn synchronisation_et_reinstallation() {
    use std::{io::{Read, Write}, net::TcpListener, sync::Mutex};
    use vorpal_desktop::{api, db::Db};

    let (private, public) = keys();
    let listener = TcpListener::bind("127.0.0.1:0").unwrap();
    let server = api::server_url(&format!("http://{}", listener.local_addr().unwrap())).unwrap();
    std::thread::spawn(move || {
        for (turn, stream) in listener.incoming().take(2).enumerate() {
            let mut stream = stream.unwrap();
            let mut buffer = [0; 4096];
            let read = stream.read(&mut buffer).unwrap();
            let request = String::from_utf8_lossy(&buffer[..read]).into_owned();
            let device = request.split("appareil=").nth(1).unwrap().split_whitespace().next().unwrap();
            let (status, body) = if turn == 0 {
                ("200 OK", serde_json::json!({"jeton": token(&private, device, "ok", NOW + 100)}).to_string())
            } else {
                ("403 Forbidden", r#"{"code":"company_suspended"}"#.to_string())
            };
            write!(stream, "HTTP/1.1 {status}\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}", body.len()).unwrap();
        }
    });
    let folder = std::env::temp_dir().join(format!("vorpal-j6-{}", std::process::id()));
    std::fs::create_dir_all(&folder).unwrap();
    let db = Mutex::new(Db::open(&folder.join("vorpal.db"), &[4; 32]).unwrap());
    assert_eq!(licence::current(&db, Some(&public), NOW).unwrap().reason, "absent");
    let client = api::client().unwrap();
    assert!(licence::sync(&client, &server, &db, Some(&public), NOW).await.unwrap().write);
    assert_eq!(licence::sync(&client, &server, &db, Some(&public), NOW).await.unwrap().reason, "suspendu");
    // Serveur injoignable : rien ne change.
    assert_eq!(licence::sync(&client, &server, &db, Some(&public), NOW).await.unwrap().reason, "suspendu");
}
