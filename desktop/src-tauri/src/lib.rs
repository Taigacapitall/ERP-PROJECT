//! Coque bureau (J4) : quatre commandes et rien d'autre (J4-4).

pub mod api;
pub mod db;
pub mod licence;
pub mod update;
pub mod secret;

use std::{
    fs,
    path::Path,
    sync::Mutex,
    time::{SystemTime, UNIX_EPOCH},
};

use serde::Serialize;
use tauri::{webview::DownloadEvent, Manager, State, WebviewUrl, WebviewWindowBuilder};
use url::Url;

/// Documents accessibles à la page. Le cookie n'en fait pas partie.
const PAGE_DOCUMENTS: [&str; 2] = ["cache", "queue"];

struct Ready {
    db: Mutex<db::Db>,
    server: Url,
    client: reqwest::Client,
}

/// Clé publique des licences, fixée à la compilation (jamais dans le dépôt).
fn licence_key() -> Option<ed25519_dalek::VerifyingKey> {
    licence::public_key(option_env!("VORPAL_LICENCE_PUBLIC_KEY"))
}

fn now() -> i64 {
    SystemTime::now().duration_since(UNIX_EPOCH).map_or(0, |elapsed| elapsed.as_secs() as i64)
}

impl Ready {
    fn licence(&self) -> Result<licence::Status, String> {
        licence::current(&self.db, licence_key().as_ref(), now())
    }

    async fn sync_licence(&self) -> Result<licence::Status, String> {
        licence::sync(&self.client, &self.server, &self.db, licence_key().as_ref(), now()).await
    }
}

struct Desktop {
    ready: Option<Ready>,
    status: Status,
}

#[derive(Clone, Serialize)]
struct Status {
    code: &'static str,
    detail: String,
}

impl Desktop {
    fn ready(&self) -> Result<&Ready, String> {
        self.ready.as_ref().ok_or_else(|| self.status.code.to_owned())
    }
}

#[tauri::command]
fn desktop_status(desktop: State<'_, Desktop>) -> Status {
    desktop.status.clone()
}

#[tauri::command]
fn store_read(desktop: State<'_, Desktop>, name: &str) -> Result<db::Document, String> {
    allowed(name)?;
    let db = desktop.ready()?.db.lock().map_err(|_| "database")?;
    db.read(name).map_err(|_| "database".into())
}

#[tauri::command]
fn store_write(desktop: State<'_, Desktop>, name: &str, value: Option<String>, rev: Option<i64>) -> Result<bool, String> {
    allowed(name)?;
    let ready = desktop.ready()?;
    let status = ready.licence()?;
    let mut db = ready.db.lock().map_err(|_| "database")?;
    if name == "queue" && !status.write {
        let old = db.read(name).map_err(|_| "database")?;
        if licence::adds_operations(old.value.as_deref(), value.as_deref()) {
            return Err("licence_read_only".into());
        }
    }
    db.write(name, value.as_deref(), rev).map_err(|_| "database".into())
}

#[tauri::command]
async fn api_request(desktop: State<'_, Desktop>, request: api::Request) -> Result<api::Response, String> {
    let ready = desktop.ready()?;
    let status = ready.licence()?;
    if !licence::request_allowed(&request.method, &request.path, &status) {
        return Ok(if status.reason == "revoque" { api::revoked_response() } else { api::read_only_response() });
    }
    // Après une connexion ou un changement d'entreprise, le jeton suit la session.
    let refresh = request.method == "POST" && licence::is_auth(&request.path);
    let response = api::forward(&ready.client, &ready.server, &ready.db, request).await?;
    if refresh && response.status < 300 {
        ready.sync_licence().await?;
    }
    Ok(response)
}

#[tauri::command]
fn licence_status(desktop: State<'_, Desktop>) -> Result<licence::Status, String> {
    desktop.ready()?.licence()
}

#[tauri::command]
async fn licence_sync(desktop: State<'_, Desktop>) -> Result<licence::Status, String> {
    desktop.ready()?.sync_licence().await
}

fn allowed(name: &str) -> Result<(), String> {
    PAGE_DOCUMENTS.contains(&name).then_some(()).ok_or_else(|| "document_refused".into())
}

/// Adresse du serveur : variable d'environnement, puis `serveur.txt`, puis valeur fixée à la compilation.
fn configured_server(config: &Path) -> Option<Url> {
    std::env::var("VORPAL_SERVER_URL")
        .ok()
        .or_else(|| fs::read_to_string(config.join("serveur.txt")).ok())
        .or_else(|| option_env!("VORPAL_SERVER_URL").filter(|url| !url.is_empty()).map(str::to_owned))
        .and_then(|raw| api::server_url(&raw))
}

fn start(data: &Path, config: &Path) -> Desktop {
    let failed = |code, detail: String| Desktop { ready: None, status: Status { code, detail } };
    let _ = fs::create_dir_all(config);
    let Some(server) = configured_server(config) else {
        return failed("config", config.join("serveur.txt").display().to_string());
    };
    if fs::create_dir_all(data).is_err() {
        return failed("database", data.display().to_string());
    }
    let path = data.join("vorpal.db");
    let Ok(key) = secret::database_key(&secret::SystemVault, &path) else {
        return failed("keyring", path.display().to_string());
    };
    match (db::Db::open(&path, &key), api::client()) {
        (Ok(db), Ok(client)) => Desktop {
            ready: Some(Ready { db: Mutex::new(db), server, client }),
            status: Status { code: "ok", detail: String::new() },
        },
        _ => failed("database", path.display().to_string()),
    }
}

pub fn run() {
    tauri::Builder::default()
        .invoke_handler(tauri::generate_handler![
            desktop_status,
            store_read,
            store_write,
            api_request,
            licence_status,
            licence_sync,
            update::update_install
        ])
        .setup(|app| {
            update::register(app.handle())?;
            let paths = app.path();
            app.manage(start(&paths.app_local_data_dir()?, &paths.app_config_dir()?));
            let downloads = paths.download_dir().ok();
            WebviewWindowBuilder::new(app, "main", WebviewUrl::default())
                .title("Vorpal Business Management")
                .inner_size(1280.0, 800.0)
                .min_inner_size(390.0, 600.0)
                // Sans ce gestionnaire, les exports et les PDF ne s'enregistrent pas partout.
                .on_download(move |_webview, event| {
                    if let DownloadEvent::Requested { destination, .. } = event {
                        if let (Some(folder), Some(name)) = (downloads.as_ref(), destination.file_name()) {
                            *destination = folder.join(name);
                        }
                    }
                    true
                })
                .build()?;
            Ok(())
        })
        .run(tauri::generate_context!())
        .expect("vorpal_desktop_start_failed");
}
