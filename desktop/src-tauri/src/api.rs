//! Seul accès réseau de l'application : relaie `/api/…` vers UN serveur configuré. Le cookie de session reste
//! du côté Rust, dans la base chiffrée ; la page ne le voit jamais.

use std::{sync::Mutex, time::Duration};

use serde::{Deserialize, Serialize};
use url::Url;

use crate::{db::Db, licence};

const COOKIE_DOCUMENT: &str = "cookie";
const REQUEST_HEADERS: [&str; 7] =
    ["accept", "accept-language", "content-type", "idempotency-key", "if-match", "if-none-match", "x-csrf-token"];

#[derive(Deserialize)]
pub struct Request {
    pub method: String,
    pub path: String,
    pub headers: Vec<(String, String)>,
    pub body: Option<Vec<u8>>,
}

#[derive(Serialize, Debug)]
pub struct Response {
    pub status: u16,
    pub headers: Vec<(String, String)>,
    pub body: Vec<u8>,
}

#[derive(Serialize, Deserialize)]
struct Cookie {
    server: String,
    pair: String,
}

/// Réponse locale en lecture seule : la file J2 la traite comme une entreprise en lecture seule et se met en pause.
pub fn read_only_response() -> Response {
    Response {
        status: 403,
        headers: vec![("content-type".into(), "application/problem+json".into())],
        body: br#"{"status":403,"code":"subscription_read_only","title":"Licence","detail":"Poste en lecture seule."}"#.to_vec(),
    }
}

/// Écriture tentée sur un poste révoqué : même refus que le serveur, la file marque « à revoir ».
pub fn revoked_response() -> Response {
    Response {
        status: 403,
        headers: vec![("content-type".into(), "application/problem+json".into())],
        body: br#"{"status":403,"code":"device_revoked","title":"Licence","detail":"Poste revoque."}"#.to_vec(),
    }
}

/// HTTPS obligatoire, sauf vers la machine elle-même (développement).
pub fn server_url(raw: &str) -> Option<Url> {
    let url = Url::parse(raw.trim()).ok()?;
    let local = matches!(url.host_str(), Some("127.0.0.1" | "localhost"));
    let secure = url.scheme() == "https" || (url.scheme() == "http" && local);
    let bare = url.path() == "/" && url.query().is_none() && url.username().is_empty() && url.password().is_none();
    (secure && bare && url.host_str().is_some()).then_some(url)
}

fn target(server: &Url, path: &str) -> Option<Url> {
    if !path.starts_with("/api/") {
        return None;
    }
    let url = server.join(path).ok()?;
    // Après normalisation (`..`, `%2e`), on doit toujours être sur le même serveur et sous `/api/`.
    (url.origin() == server.origin() && url.path().starts_with("/api/")).then_some(url)
}

pub fn client() -> reqwest::Result<reqwest::Client> {
    reqwest::Client::builder()
        .redirect(reqwest::redirect::Policy::none())
        .connect_timeout(Duration::from_secs(5))
        .timeout(Duration::from_secs(60))
        .build()
}

pub async fn forward(client: &reqwest::Client, server: &Url, db: &Mutex<Db>, request: Request) -> Result<Response, String> {
    let url = target(server, &request.path).ok_or("path_refused")?;
    let method = match request.method.as_str() {
        "GET" => reqwest::Method::GET,
        "HEAD" => reqwest::Method::HEAD,
        "POST" => reqwest::Method::POST,
        "PUT" => reqwest::Method::PUT,
        "PATCH" => reqwest::Method::PATCH,
        "DELETE" => reqwest::Method::DELETE,
        _ => return Err("method_refused".into()),
    };
    let origin = server.origin().ascii_serialization();
    let mut outgoing = client.request(method, url);
    for (name, value) in &request.headers {
        if REQUEST_HEADERS.contains(&name.to_ascii_lowercase().as_str()) {
            outgoing = outgoing.header(name, value);
        }
    }
    outgoing = outgoing.header(licence::POSTE_HEADER, licence::device_id(db)?);
    let stored = db.lock().map_err(|_| "database")?.read(COOKIE_DOCUMENT).map_err(|_| "database")?;
    if let Some(cookie) = stored.value.and_then(|raw| serde_json::from_str::<Cookie>(&raw).ok()) {
        if cookie.server == origin {
            outgoing = outgoing.header("cookie", cookie.pair);
        }
    }
    if let Some(body) = request.body {
        outgoing = outgoing.body(body);
    }
    let response = outgoing.send().await.map_err(|_| "network")?;
    let status = response.status().as_u16();
    let mut headers = Vec::new();
    for (name, value) in response.headers() {
        let Ok(value) = value.to_str() else { continue };
        if name.as_str() == "set-cookie" {
            remember(db, &origin, value)?;
        } else {
            headers.push((name.as_str().to_owned(), value.to_owned()));
        }
    }
    let body = response.bytes().await.map_err(|_| "network")?.to_vec();
    if status == 403 && serde_json::from_slice::<serde_json::Value>(&body).is_ok_and(|v| v["code"] == "device_revoked") {
        licence::mark_revoked(db)?;
    }
    Ok(Response { status, headers, body })
}

fn remember(db: &Mutex<Db>, server: &str, header: &str) -> Result<(), String> {
    let mut parts = header.split(';').map(str::trim);
    let pair = parts.next().unwrap_or_default();
    let gone = pair.split_once('=').is_none_or(|(_, value)| value.is_empty() || value == "\"\"")
        || parts.any(|part| part.eq_ignore_ascii_case("max-age=0"));
    let value = if gone {
        None
    } else {
        Some(serde_json::to_string(&Cookie { server: server.into(), pair: pair.into() }).map_err(|_| "database")?)
    };
    db.lock().map_err(|_| "database")?.write(COOKIE_DOCUMENT, value.as_deref(), None).map_err(|_| "database")?;
    Ok(())
}
