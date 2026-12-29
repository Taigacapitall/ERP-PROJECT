//! Mises à jour signées (J6-5) : la signature est vérifiée par le greffon Tauri avant toute installation.
//! Sans clé publique ni adresse à la compilation, la fonction est désactivée.

use tauri::{AppHandle, Runtime};
use tauri_plugin_updater::UpdaterExt;
use url::Url;

fn configuration() -> Option<(&'static str, Url)> {
    let key = option_env!("VORPAL_UPDATE_PUBLIC_KEY").filter(|key| !key.is_empty())?;
    let url = Url::parse(option_env!("VORPAL_UPDATE_URL")?).ok()?;
    (url.scheme() == "https").then_some((key, url))
}

pub fn register<R: Runtime>(app: &AppHandle<R>) -> tauri::Result<()> {
    if let Some((key, _)) = configuration() {
        app.plugin(tauri_plugin_updater::Builder::new().pubkey(key).build())?;
    }
    Ok(())
}

/// `disabled`, `none` ou `installed` (effective au prochain démarrage).
#[tauri::command]
pub async fn update_install<R: Runtime>(app: AppHandle<R>) -> Result<&'static str, String> {
    let Some((_, url)) = configuration() else { return Ok("disabled") };
    let updater = app
        .updater_builder()
        .endpoints(vec![url])
        .and_then(|builder| builder.build())
        .map_err(|_| "update")?;
    match updater.check().await.map_err(|_| "update")? {
        None => Ok("none"),
        Some(update) => {
            update.download_and_install(|_, _| {}, || {}).await.map_err(|_| "update")?;
            Ok("installed")
        }
    }
}
