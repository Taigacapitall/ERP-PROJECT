# Lancer Vorpal en développement (page de connexion, brique E2)

Deux terminaux : l'API (terminal 1) et le serveur web (terminal 2). Prérequis : Docker, Python (venv `.venv`), Node.js 22.

## Terminal 1 : base, données et API

```bash
cd ~/Downloads/"vorpal erp"
source .venv/bin/activate

# PostgreSQL 16 jetable (port 55432, ne touche pas au docker-compose.yml principal)
docker compose -f web/e2e/docker-compose.e2e.yml up -d --wait

# Configuration : la clé maître est générée pour cette session
export VORPAL_MASTER_KEY="$(python -c 'from vorpal.plateforme.security.secrets import generate_master_key as g; print(g("dev"))')"
export VORPAL_CONTROL_DATABASE_URL=postgresql://vorpal:vorpal_e2e@127.0.0.1:55432/vorpal_e2e
export VORPAL_ADMIN_DATABASE_URL=$VORPAL_CONTROL_DATABASE_URL

# Données de développement (une seule fois : crée le marqueur, les entreprises et les comptes)
python scripts/dev_seed.py --init-dev-database --credentials-file /tmp/identifiants.json

# API protégée sur http://127.0.0.1:8000
uvicorn --factory vorpal.plateforme.api.bootstrap:create_app_from_environ --host 127.0.0.1 --port 8000
```

## Terminal 2 : serveur web

```bash
cd ~/Downloads/"vorpal erp"/web
npm run dev
```

Ouvrir http://127.0.0.1:5173/ (le serveur web relaie `/api` vers l'API sur le port 8000).

## Comptes de développement

- Mot de passe commun : `Vorpal-Dev-2026!x`
- Comptes : `<cas>@dev.vorpal.test` (par exemple `lecteur@`, `admin@`, `multi@` pour deux entreprises).
- Le mot de passe temporaire et les secrets TOTP sont affichés par `dev_seed.py` et écrits dans `/tmp/identifiants.json`.

## Remarques

- La clé `VORPAL_MASTER_KEY` doit rester la même entre les données de développement et l'API : les accès aux bases des
  entreprises sont chiffrés avec elle. Si vous relancez l'API dans un autre terminal, réexportez la même clé, ou remettez
  tout à zéro avec `python scripts/dev_seed.py` (nouvelle clé exportée avant).
- Remettre les données à zéro : `python scripts/dev_seed.py` (refuse une base sans le marqueur `vorpal:development`).
- Parcours complet automatisé (base, API, web, Playwright) : `bash ~/Downloads/vorpal_e2_delivery/verify_e2.sh "$PWD"`.

## Arrêt

```bash
# Ctrl+C dans chaque terminal, puis :
docker compose -f web/e2e/docker-compose.e2e.yml down -v
```
