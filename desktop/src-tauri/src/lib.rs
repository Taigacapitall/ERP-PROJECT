//! Coque bureau (J4) : quatre commandes et rien d'autre (J4-4).

pub mod api;
pub mod db;
pub mod secret;

use std::{fs, path::Path, sync::Mutex};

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
    let mut db = desktop.ready()?.db.lock().map_err(|_| "database")?;
    db.write(name, value.as_deref(), rev).map_err(|_| "database".into())
}

#[tauri::command]
async fn api_request(desktop: State<'_, Desktop>, request: api::Request) -> Result<api::Response, String> {
    let ready = desktop.ready()?;
    api::forward(&ready.client, &ready.server, &ready.db, request).await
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
        .invoke_handler(tauri::generate_handler![desktop_status, store_read, store_write, api_request])
        .setup(|app| {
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
