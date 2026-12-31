//! J6b : parcours de licence contre un VRAI serveur Vorpal. Lancé par `scripts/j6b_essai_serveur.sh`.
//! L'expiration et l'horloge reculée sont simulées en passant une autre heure au code de licence.

use std::{process::Command, sync::Mutex, time::{SystemTime, UNIX_EPOCH}};

use vorpal_desktop::{api, db::Db, licence};

fn subscription(status: &str) {
    let done = Command::new("python")
        .args(["scripts/c7_subscription.py", "set", "--entreprise", "acme", "--operateur", "essai", "--motif", "essai J6b", "--statut", status])
        .current_dir(concat!(env!("CARGO_MANIFEST_DIR"), "/../.."))
        .status()
        .unwrap();
    assert!(done.success(), "abonnement {status}");
    std::thread::sleep(std::time::Duration::from_secs(31)); // le serveur revérifie l'abonnement toutes les 30 s
}

#[tokio::test(flavor = "multi_thread")] // la pause ne doit pas geler les connexions
#[ignore = "demande un serveur : scripts/j6b_essai_serveur.sh"]
async fn activation_grace_expiration_horloge_revocation() {
    let server = api::server_url(&std::env::var("J6B_SERVEUR").unwrap()).unwrap();
    let key = licence::public_key(std::env::var("J6B_CLE_PUBLIQUE").ok().as_deref()).expect("clé publique");
    let now = SystemTime::now().duration_since(UNIX_EPOCH).unwrap().as_secs() as i64;
    let folder = std::env::temp_dir().join(format!("vorpal-j6b-{}", std::process::id()));
    std::fs::create_dir_all(&folder).unwrap();
    let db = Mutex::new(Db::open(&folder.join("vorpal.db"), &[5; 32]).unwrap());
    let client = api::client().unwrap();

    let login = api::Request {
        method: "POST".into(),
        path: "/api/v1/auth/login".into(),
        headers: vec![("content-type".into(), "application/json".into())],
        body: Some(serde_json::to_vec(&serde_json::json!({"email": std::env::var("J6B_EMAIL").unwrap(), "password": std::env::var("J6B_MOT_DE_PASSE").unwrap()})).unwrap()),
    };
    let response = api::forward(&client, &server, &db, login).await.unwrap();
    assert_eq!(response.status, 200, "connexion");
    let body: serde_json::Value = serde_json::from_slice(&response.body).unwrap();
    let csrf = body["csrf_token"].as_str().unwrap().to_owned();
    let sync = || licence::sync(&client, &server, &db, Some(&key), now);

    assert_eq!(sync().await.unwrap().reason, "ok");
    println!("OK activation");

    subscription("grace");
    let grace = sync().await.unwrap();
    assert_eq!(grace.reason, "lecture_seule");
    assert!(licence::request_allowed("GET", "/api/v1/customers", &grace));
    assert!(!licence::request_allowed("POST", "/api/v1/customers", &grace));
    println!("OK grâce en lecture seule");
    subscription("actif");
    assert_eq!(sync().await.unwrap().reason, "ok");

    let expired = licence::current(&db, Some(&key), now + 8 * 86_400).unwrap();
    assert_eq!(expired.reason, "expire");
    let export = api::Request { method: "GET".into(), path: "/api/v1/customers".into(), headers: vec![], body: None };
    assert!(licence::request_allowed(&export.method, &export.path, &expired));
    assert_eq!(api::forward(&client, &server, &db, export).await.unwrap().status, 200);
    println!("OK expiration : écriture refusée, lecture servie par le serveur");

    assert_eq!(licence::current(&db, Some(&key), now).unwrap().reason, "horloge");
    assert_eq!(sync().await.unwrap().reason, "ok");
    println!("OK horloge reculée détectée, puis réparée par le serveur");

    let device = {
        let raw = db.lock().unwrap().read("licence").unwrap().value.unwrap();
        serde_json::from_str::<licence::State>(&raw).unwrap().device
    };
    let revoke = api::Request {
        method: "POST".into(),
        path: format!("/api/v1/licence/appareils/{device}/revoke"),
        headers: vec![("x-csrf-token".into(), csrf)],
        body: None,
    };
    assert_eq!(api::forward(&client, &server, &db, revoke).await.unwrap().status, 200);
    let revoked = sync().await.unwrap();
    assert_eq!(revoked.reason, "revoque");
    assert!(!revoked.write);
    println!("OK révocation");
}
