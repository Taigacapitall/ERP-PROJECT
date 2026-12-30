use std::{
    cell::RefCell,
    io::{Read, Write},
    net::TcpListener,
    path::PathBuf,
    sync::{Arc, Mutex},
};

use vorpal_desktop::{api, db::Db, secret};

fn fresh(name: &str) -> PathBuf {
    let folder = std::env::temp_dir().join(format!("vorpal-j4-{}-{name}", std::process::id()));
    let _ = std::fs::remove_dir_all(&folder);
    std::fs::create_dir_all(&folder).unwrap();
    folder.join("vorpal.db")
}

#[test]
fn donnees_persistantes_apres_reouverture() {
    let path = fresh("persistance");
    assert!(Db::open(&path, &[7; 32]).unwrap().write("queue", Some("en attente"), Some(0)).unwrap());
    let reread = Db::open(&path, &[7; 32]).unwrap().read("queue").unwrap();
    assert_eq!((reread.value.as_deref(), reread.rev), (Some("en attente"), 1));
}

#[test]
fn illisible_sans_la_cle() {
    let path = fresh("chiffrement");
    Db::open(&path, &[7; 32]).unwrap().write("cache", Some("Alpha SARL"), None).unwrap();
    let raw = std::fs::read(&path).unwrap();
    assert!(!raw.starts_with(b"SQLite format 3"));
    assert!(!raw.windows(10).any(|w| w == b"Alpha SARL"));
    assert!(Db::open(&path, &[8; 32]).is_err());
    assert!(rusqlite::Connection::open(&path).unwrap().query_row("SELECT count(*) FROM sqlite_master", [], |r| r.get::<_, i64>(0)).is_err());
    assert_eq!(std::fs::read(&path).unwrap(), raw, "un échec d'ouverture ne modifie rien");
}

#[test]
fn ecriture_concurrente_refusee() {
    let mut db = Db::open(&fresh("revision"), &[1; 32]).unwrap();
    assert!(db.write("queue", Some("a"), Some(0)).unwrap());
    assert!(!db.write("queue", Some("b"), Some(0)).unwrap());
    assert!(db.write("queue", None, None).unwrap());
    assert!(!db.write("queue", Some("tardif"), Some(1)).unwrap());
    assert_eq!(db.read("queue").unwrap().value, None);
}

#[derive(Default)]
struct Fake(RefCell<Option<Vec<u8>>>);
impl secret::Vault for Fake {
    fn get(&self) -> Result<Option<Vec<u8>>, ()> {
        Ok(self.0.borrow().clone())
    }
    fn set(&self, key: &[u8]) -> Result<(), ()> {
        *self.0.borrow_mut() = Some(key.to_vec());
        Ok(())
    }
}

#[test]
fn cle_perdue_la_base_n_est_pas_remplacee() {
    let path = fresh("cle");
    let vault = Fake::default();
    let key = secret::database_key(&vault, &path).unwrap();
    assert_eq!(secret::database_key(&vault, &path).unwrap(), key);
    std::fs::write(&path, b"base existante").unwrap();
    assert!(secret::database_key(&Fake::default(), &path).is_err());
}

#[test]
fn adresses_refusees() {
    assert!(api::server_url("https://erp.exemple.cd\n").is_some());
    assert!(api::server_url("http://127.0.0.1:8000").is_some());
    for bad in ["http://erp.exemple.cd", "https://a:b@exemple.cd", "https://exemple.cd/sous", "file:///etc/passwd", ""] {
        assert!(api::server_url(bad).is_none(), "{bad}");
    }
}

#[tokio::test]
async fn relais_cookie_garde_en_base_et_chemins_hors_api_refuses() {
    let listener = TcpListener::bind("127.0.0.1:0").unwrap();
    let server = api::server_url(&format!("http://{}", listener.local_addr().unwrap())).unwrap();
    let seen = Arc::new(Mutex::new(Vec::new()));
    let log = seen.clone();
    std::thread::spawn(move || {
        for stream in listener.incoming().take(2) {
            let mut stream = stream.unwrap();
            let mut buffer = [0; 4096];
            let read = stream.read(&mut buffer).unwrap();
            log.lock().unwrap().push(String::from_utf8_lossy(&buffer[..read]).to_lowercase());
            stream.write_all(b"HTTP/1.1 200 OK\r\nSet-Cookie: s=abc; Max-Age=60; HttpOnly\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok").unwrap();
        }
    });
    let path = fresh("relais");
    let db = Mutex::new(Db::open(&path, &[3; 32]).unwrap());
    let client = api::client().unwrap();
    let request = |path: &str| api::Request {
        method: "GET".into(),
        path: path.into(),
        headers: vec![("Cookie".into(), "vole=1".into()), ("X-CSRF-Token".into(), "jeton".into())],
        body: None,
    };
    let first = api::forward(&client, &server, &db, request("/api/v1/auth/me")).await.unwrap();
    assert!(first.headers.iter().all(|(name, _)| name != "set-cookie"));
    drop(db);
    let db = Mutex::new(Db::open(&path, &[3; 32]).unwrap()); // redémarrage
    api::forward(&client, &server, &db, request("/api/v1/auth/me")).await.unwrap();
    let seen = seen.lock().unwrap().clone(); // verrou relâché avant les await
    assert!(!seen[0].contains("cookie:"), "le cookie fourni par la page est ignoré");
    assert!(seen[1].contains("cookie: s=abc") && seen[1].contains("x-csrf-token: jeton"));
    for bad in ["/healthz", "/api/../admin", "/api/%2e%2e/admin", "//autre.exemple/api/x", "https://autre.exemple/api/x"] {
        assert_eq!(api::forward(&client, &server, &db, request(bad)).await.unwrap_err(), "path_refused", "{bad}");
    }
}
