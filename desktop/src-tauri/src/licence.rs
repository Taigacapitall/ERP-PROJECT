//! Licence du poste (J6, ADR-059) : jeton Ed25519 vérifié ici, lecture seule appliquée ici.
//! La page ne peut ni lire ni écrire le document `licence`.

use std::sync::Mutex;

use base64::{engine::general_purpose::{STANDARD, URL_SAFE_NO_PAD}, Engine};
use ed25519_dalek::{Signature, VerifyingKey};
use serde::{Deserialize, Serialize};
use url::Url;

use crate::{api, db::Db};

const DOCUMENT: &str = "licence";
/// Refus `device_revoked` reçu du serveur ; levé par un jeton accepté. La page n'y accède pas.
const REVOKED: &str = "revocation";
/// En-tête qui lie la session au poste, posé ici et jamais par la page.
pub const POSTE_HEADER: &str = "x-vorpal-poste";
/// Écart d'horloge toléré (secondes).
const TOLERANCE: i64 = 300;

#[derive(Deserialize, Clone, Debug)]
pub struct Claims {
    pub v: u8,
    pub ent: String,
    pub dev: String,
    pub iat: i64,
    pub exp: i64,
    pub statut: String,
    pub modules: Vec<String>,
}

#[derive(Serialize, Deserialize, Default, Clone)]
pub struct State {
    pub device: String,
    pub token: Option<String>,
    /// Heure la plus récente connue : une horloge reculée se voit.
    pub last_seen: i64,
    pub suspended: bool,
}

#[derive(Serialize, Debug, Clone, PartialEq)]
pub struct Status {
    pub write: bool,
    pub reason: &'static str,
    pub until: Option<i64>,
    pub modules: Vec<String>,
}

/// Clé publique fixée à la compilation. Absente ou illisible : aucun jeton n'est accepté.
pub fn public_key(encoded: Option<&str>) -> Option<VerifyingKey> {
    let bytes: [u8; 32] = STANDARD.decode(encoded?.trim()).ok()?.try_into().ok()?;
    VerifyingKey::from_bytes(&bytes).ok()
}

pub fn verify(token: &str, key: &VerifyingKey) -> Option<Claims> {
    let (body, signature) = token.split_once('.')?;
    let signature = Signature::from_slice(&URL_SAFE_NO_PAD.decode(signature).ok()?).ok()?;
    key.verify_strict(body.as_bytes(), &signature).ok()?;
    let claims: Claims = serde_json::from_slice(&URL_SAFE_NO_PAD.decode(body).ok()?).ok()?;
    (claims.v == 1).then_some(claims)
}

pub fn evaluate(state: &State, key: Option<&VerifyingKey>, now: i64) -> Status {
    let refused = |reason| Status { write: false, reason, until: None, modules: Vec::new() };
    let Some(key) = key else { return refused("cle_absente") };
    if state.suspended {
        return refused("suspendu");
    }
    let Some(token) = state.token.as_deref() else { return refused("absent") };
    let Some(claims) = verify(token, key) else { return refused("invalide") };
    if claims.dev != state.device {
        return refused("appareil");
    }
    let reason = match claims.statut.as_str() {
        "revoque" => "revoque",
        _ if now.saturating_add(TOLERANCE) < state.last_seen.max(claims.iat) => "horloge",
        _ if now >= claims.exp => "expire",
        "ok" => "ok",
        _ => "lecture_seule",
    };
    Status { write: reason == "ok", reason, until: Some(claims.exp), modules: claims.modules }
}

/// Un jeton reçu du serveur ne remplace l'ancien que s'il est signé et destiné à ce poste.
/// Son heure d'émission devient la référence : une horloge corrigée n'est pas punie.
pub fn accept(state: &mut State, token: &str, key: &VerifyingKey) -> bool {
    match verify(token, key) {
        Some(claims) if claims.dev == state.device => {
            state.token = Some(token.to_owned());
            state.last_seen = claims.iat;
            state.suspended = false;
            true
        }
        _ => false,
    }
}

fn load(db: &mut Db) -> Result<State, String> {
    let stored = db.read(DOCUMENT).map_err(|_| "database")?.value;
    if let Some(state) = stored.and_then(|raw| serde_json::from_str::<State>(&raw).ok()) {
        return Ok(state);
    }
    let mut random = [0u8; 16];
    getrandom::fill(&mut random).map_err(|_| "database")?;
    let device = format!("bureau-{}", random.iter().map(|byte| format!("{byte:02x}")).collect::<String>());
    let state = State { device, ..State::default() };
    save(db, &state)?;
    Ok(state)
}

fn save(db: &mut Db, state: &State) -> Result<(), String> {
    let raw = serde_json::to_string(state).map_err(|_| "database")?;
    db.write(DOCUMENT, Some(&raw), None).map_err(|_| "database")?;
    Ok(())
}

/// Identifiant du poste, créé au premier appel.
pub fn device_id(db: &Mutex<Db>) -> Result<String, String> {
    Ok(load(&mut *db.lock().map_err(|_| "database")?)?.device)
}

fn set_revoked(db: &mut Db, revoked: bool) -> Result<(), String> {
    db.write(REVOKED, revoked.then_some("1"), None).map_err(|_| "database")?;
    Ok(())
}

pub fn mark_revoked(db: &Mutex<Db>) -> Result<(), String> {
    set_revoked(&mut *db.lock().map_err(|_| "database")?, true)
}

/// Vérification au démarrage et avant chaque écriture ; retient l'heure la plus avancée.
pub fn current(db: &Mutex<Db>, key: Option<&VerifyingKey>, now: i64) -> Result<Status, String> {
    let mut db = db.lock().map_err(|_| "database")?;
    let mut state = load(&mut db)?;
    let mut status = evaluate(&state, key, now);
    if db.read(REVOKED).map_err(|_| "database")?.value.is_some() {
        status = Status { write: false, reason: "revoque", until: None, modules: Vec::new() };
    }
    if now > state.last_seen {
        state.last_seen = now;
        save(&mut db, &state)?;
    }
    Ok(status)
}

/// Point d'appel pour la synchronisation (J5). Hors ligne ou session absente : rien ne change.
pub async fn sync(
    client: &reqwest::Client,
    server: &Url,
    db: &Mutex<Db>,
    key: Option<&VerifyingKey>,
    now: i64,
) -> Result<Status, String> {
    let device = load(&mut *db.lock().map_err(|_| "database")?)?.device;
    let request = api::Request {
        method: "GET".into(),
        path: format!("/api/v1/licence?appareil={device}"),
        headers: vec![("accept".into(), "application/json".into())],
        body: None,
    };
    if let (Some(key), Ok(response)) = (key, api::forward(client, server, db, request).await) {
        let body: serde_json::Value = serde_json::from_slice(&response.body).unwrap_or_default();
        let mut locked = db.lock().map_err(|_| "database")?;
        let mut state = load(&mut locked)?;
        if response.status == 200 {
            if body["jeton"].as_str().is_some_and(|token| accept(&mut state, token, key)) {
                save(&mut locked, &state)?;
                set_revoked(&mut locked, false)?;
            }
        } else if response.status == 403 && body["code"] == "company_suspended" {
            state.suspended = true;
            save(&mut locked, &state)?;
        }
    }
    current(db, key, now)
}

/// En lecture seule : lectures (donc exports) et authentification seulement.
pub fn request_allowed(method: &str, path: &str, status: &Status) -> bool {
    status.write || matches!(method, "GET" | "HEAD") || is_auth(path)
}

pub fn is_auth(path: &str) -> bool {
    // Aucun détour (`..`, encodage) ne doit passer pour une route d'authentification.
    let path = path.split('?').next().unwrap_or_default();
    path.starts_with("/api/v1/auth/") && !path.contains("..") && !path.contains('%') && !path.contains('\\')
}

/// La file J2 en lecture seule : on peut la mettre à jour ou la vider, jamais y ajouter.
pub fn adds_operations(old: Option<&str>, new: Option<&str>) -> bool {
    let ids = |raw: Option<&str>| -> Vec<String> {
        let value: serde_json::Value = raw.and_then(|r| serde_json::from_str(r).ok()).unwrap_or_default();
        let operations = value["operations"].as_array().cloned().unwrap_or_default();
        operations.iter().map(|op| op["entityId"].to_string()).collect()
    };
    let known = ids(old);
    ids(new).iter().any(|id| !known.contains(id))
}
