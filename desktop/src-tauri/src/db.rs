//! Base locale SQLite chiffrée (SQLCipher). Quelques documents nommés, chacun avec une révision :
//! l'écriture n'aboutit que si la révision lue est toujours la bonne.

use std::{path::Path, time::Duration};

use rusqlite::{Connection, OptionalExtension, TransactionBehavior};

pub struct Db(Connection);

#[derive(Debug, PartialEq, serde::Serialize)]
pub struct Document {
    pub value: Option<String>,
    pub rev: i64,
}

impl Db {
    /// Échoue si la clé est mauvaise ou si le fichier n'est pas une base chiffrée. Ne détruit jamais rien.
    pub fn open(path: &Path, key: &[u8; 32]) -> rusqlite::Result<Self> {
        let connection = Connection::open(path)?;
        let hex: String = key.iter().map(|byte| format!("{byte:02x}")).collect();
        connection.execute_batch(&format!("PRAGMA key = \"x'{hex}'\";"))?;
        connection.busy_timeout(Duration::from_secs(5))?;
        // Première lecture réelle : c'est ici qu'une mauvaise clé se voit.
        connection.query_row("SELECT count(*) FROM sqlite_master", [], |row| row.get::<_, i64>(0))?;
        connection.execute_batch(
            "PRAGMA secure_delete = ON;
             PRAGMA synchronous = FULL;
             CREATE TABLE IF NOT EXISTS documents (name TEXT PRIMARY KEY, value TEXT, rev INTEGER NOT NULL);",
        )?;
        Ok(Self(connection))
    }

    pub fn read(&self, name: &str) -> rusqlite::Result<Document> {
        let found = self
            .0
            .query_row("SELECT value, rev FROM documents WHERE name = ?1", [name], |row| {
                Ok(Document { value: row.get(0)?, rev: row.get(1)? })
            })
            .optional()?;
        Ok(found.unwrap_or(Document { value: None, rev: 0 }))
    }

    /// `expected` absent : écriture forcée. La ligne effacée garde sa révision (pas de retour en arrière).
    pub fn write(&mut self, name: &str, value: Option<&str>, expected: Option<i64>) -> rusqlite::Result<bool> {
        let transaction = self.0.transaction_with_behavior(TransactionBehavior::Immediate)?;
        let current: i64 = transaction
            .query_row("SELECT rev FROM documents WHERE name = ?1", [name], |row| row.get(0))
            .optional()?
            .unwrap_or(0);
        if expected.is_some_and(|rev| rev != current) {
            return Ok(false);
        }
        transaction.execute(
            "INSERT INTO documents (name, value, rev) VALUES (?1, ?2, ?3)
             ON CONFLICT(name) DO UPDATE SET value = ?2, rev = ?3",
            rusqlite::params![name, value, current + 1],
        )?;
        transaction.commit()?;
        Ok(true)
    }
}
