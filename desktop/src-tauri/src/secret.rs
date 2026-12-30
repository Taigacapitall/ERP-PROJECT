//! Clé de la base, gardée dans le coffre du système (J4-3) : jamais dans le code ni à côté de la base.

// L'erreur `()` est voulue : aucun détail du coffre ne doit remonter ni être journalisé.
#![allow(clippy::result_unit_err)]

use std::path::Path;

pub trait Vault {
    /// `Ok(None)` : coffre joignable, aucune clé. `Err` : coffre indisponible.
    fn get(&self) -> Result<Option<Vec<u8>>, ()>;
    fn set(&self, key: &[u8]) -> Result<(), ()>;
}

pub struct SystemVault;

impl SystemVault {
    fn entry() -> Result<keyring::Entry, ()> {
        keyring::Entry::new("agency.vorpal.bm", "cle-base-locale").map_err(|_| ())
    }
}

impl Vault for SystemVault {
    fn get(&self) -> Result<Option<Vec<u8>>, ()> {
        match Self::entry()?.get_secret() {
            Ok(secret) => Ok(Some(secret)),
            Err(keyring::Error::NoEntry) => Ok(None),
            Err(_) => Err(()),
        }
    }

    fn set(&self, key: &[u8]) -> Result<(), ()> {
        Self::entry()?.set_secret(key).map_err(|_| ())
    }
}

/// Une clé n'est créée que s'il n'y a PAS encore de base : sinon on rendrait la base illisible pour toujours.
pub fn database_key(vault: &dyn Vault, database: &Path) -> Result<[u8; 32], ()> {
    if let Some(secret) = vault.get()? {
        return secret.try_into().map_err(|_| ());
    }
    if database.exists() {
        return Err(());
    }
    let mut key = [0u8; 32];
    getrandom::fill(&mut key).map_err(|_| ())?;
    vault.set(&key)?;
    Ok(key)
}
