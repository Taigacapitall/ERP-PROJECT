//! J6-5 : une mise à jour mal signée est refusée par le greffon Tauri.
//! La paire de test a été générée hors dépôt : seules la clé publique et une signature sont ici.

use std::{io::{Read, Write}, net::TcpListener};

use tauri::test::{mock_builder, mock_context, noop_assets};
use tauri_plugin_updater::UpdaterExt;

const PUBLIC: &str = "dW50cnVzdGVkIGNvbW1lbnQ6IG1pbmlzaWduIHB1YmxpYyBrZXk6IDkzQTBFRUEzQUY5MDU3N0YKUldSL1Y1Q3ZvKzZnazRjZ2p0ZEJTVjRxTDFCT1lBWFZ0Ti91azZDZ1NWaHhwQ3JNTXZnbU1GR0QK";
const SIGNATURE: &str = "dW50cnVzdGVkIGNvbW1lbnQ6IHNpZ25hdHVyZSBmcm9tIHRhdXJpIHNlY3JldCBrZXkKUlVSL1Y1Q3ZvKzZnazBoZUt6Z0RoOEpRUEdva2xneHpTT0hRWTFrSG8wUTBJUVVPc1ZoNngxSzc4Y2t4QzRlcktPOE13a255UHc2aCtCN3lYcGE2NmhHd3pPUEsxYlZyNkFBPQp0cnVzdGVkIGNvbW1lbnQ6IHRpbWVzdGFtcDoxNzk4NTI3NTgzCWZpbGU6cGFxdWV0LmJpbgpsWXJFQkUvYmEzRFNjWXRTa004dmc2WFNVT2I1ZHlvVUNpdnh0bGtzMEdwL1c2TWRrSGRhS3NjVFNTOUlyV0xuZk45U0hWS2d0dkxiR0YweUxtU2ZCUT09Cg==";
const PACKAGE: &str = "vorpal-mise-a-jour-de-test";

async fn download(content: &'static str) -> bool {
    let listener = TcpListener::bind("127.0.0.1:0").unwrap();
    let base = format!("http://{}", listener.local_addr().unwrap());
    let manifest_base = base.clone();
    std::thread::spawn(move || {
        for stream in listener.incoming().take(2) {
            let mut stream = stream.unwrap();
            let mut buffer = [0; 4096];
            let read = stream.read(&mut buffer).unwrap();
            let body = if buffer[..read].starts_with(b"GET /latest.json") {
                let target = format!("{}-{}", std::env::consts::OS, std::env::consts::ARCH).replace("macos", "darwin");
                let mut platforms = serde_json::Map::new();
                platforms.insert(target, serde_json::json!({"url": format!("{manifest_base}/paquet"), "signature": SIGNATURE}));
                serde_json::json!({"version": "99.0.0", "platforms": platforms}).to_string()
            } else {
                content.to_string()
            };
            write!(stream, "HTTP/1.1 200 OK\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}", body.len()).unwrap();
        }
    });
    let mut context = mock_context(noop_assets());
    context.config_mut().plugins.0.insert(
        "updater".into(),
        serde_json::json!({"pubkey": "", "endpoints": [], "dangerousInsecureTransportProtocol": true}),
    );
    let app = mock_builder().plugin(tauri_plugin_updater::Builder::new().pubkey(PUBLIC).build()).build(context).unwrap();
    let updater = app.updater_builder().endpoints(vec![format!("{base}/latest.json").parse().unwrap()]).unwrap().build().unwrap();
    let update = updater.check().await.unwrap().expect("version 99.0.0 annoncée");
    update.download(|_, _| {}, || {}).await.is_ok()
}

#[tokio::test(flavor = "multi_thread")]
async fn signature_verifiee_avant_installation() {
    assert!(download(PACKAGE).await, "le paquet signé passe");
    assert!(!download("vorpal-mise-a-jour-alteree").await, "le paquet altéré est refusé");
}
