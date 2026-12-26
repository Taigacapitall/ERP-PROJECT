#!/usr/bin/env bash
# Exécuté UNE fois par l'image postgres, à la création de la base (D-5, ADR-042).
# Rôle d'administration : CREATEROLE et CREATEDB, jamais superutilisateur.
set -euo pipefail
: "${VORPAL_DB_PASSWORD:?}"
psql -v ON_ERROR_STOP=1 -v pw="$VORPAL_DB_PASSWORD" -U "$POSTGRES_USER" -d postgres <<'SQL'
CREATE ROLE vorpal_admin LOGIN CREATEROLE CREATEDB PASSWORD :'pw';
-- PostgreSQL 16 : sans ceci, l'administrateur ne peut pas donner une base au rôle qu'il crée.
ALTER ROLE vorpal_admin SET createrole_self_grant = 'set, inherit';
-- Arrêter les processus (autovacuum compris) avant de supprimer ou renommer une base.
-- N'autorise jamais à arrêter un processus de superutilisateur.
GRANT pg_signal_backend TO vorpal_admin;
CREATE DATABASE vorpal_control OWNER vorpal_admin;
REVOKE ALL ON DATABASE vorpal_control FROM PUBLIC;
SQL
