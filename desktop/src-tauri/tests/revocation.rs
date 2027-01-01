//! Poste révoqué : l'identifiant part avec chaque requête, et le refus du serveur ferme les écritures ici.

use std::{
    io::{Read, Write},
    net::TcpListener,
    sync::{Arc, Mutex},
};

use vorpal_desktop::{api, db::Db, licence};

#[tokio::test]
async fn poste_marque_sur_chaque_requete_et_ferme_apres_refus() {
    let listener = TcpListener::bind("127.0.0.1:0").unwrap();
    let server = api::server_url(&format!("http://{}", listener.local_addr().unwrap())).unwrap();
    let seen = Arc::new(Mutex::new(Vec::new()));
    let log = seen.clone();
    std::thread::spawn(move || {
        for stream in listener.incoming().take(1) {
            let mut stream = stream.unwrap();
            let mut buffer = [0; 4096];
            let read = stream.read(&mut buffer).unwrap();
            log.lock().unwrap().push(String::from_utf8_lossy(&buffer[..read]).to_lowercase());
            let body = r#"{"status":403,"code":"device_revoked"}"#;
            let reply = format!(
                "HTTP/1.1 403 Forbidden\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}",
                body.len()
            );
            stream.write_all(reply.as_bytes()).unwrap();
        }
    });
    let folder = std::env::temp_dir().join(format!("vorpal-revocation-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&folder);
    std::fs::create_dir_all(&folder).unwrap();
    let db = Mutex::new(Db::open(&folder.join("vorpal.db"), &[5; 32]).unwrap());
    let request = api::Request {
        method: "POST".into(),
        path: "/api/v1/auth/login".into(),
        headers: vec![("X-Vorpal-Poste".into(), "bureau-forge".into())],
        body: None,
    };
    let response = api::forward(&api::client().unwrap(), &server, &db, request).await.unwrap();
    assert_eq!(response.status, 403);
    let sent = seen.lock().unwrap()[0].clone();
    let device = licence::device_id(&db).unwrap();
    assert!(sent.contains(&format!("x-vorpal-poste: {device}")));
    assert!(!sent.contains("bureau-forge"), "la page ne choisit pas l'identifiant");
    let key = ed25519_dalek::SigningKey::from_bytes(&[9; 32]).verifying_key();
    let status = licence::current(&db, Some(&key), 1_800_000_000).unwrap();
    assert_eq!((status.write, status.reason), (false, "revoque"));
}
