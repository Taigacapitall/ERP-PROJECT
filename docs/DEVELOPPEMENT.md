# Lancer et vérifier Vorpal Business Management en développement

Rédigé en E3 à partir de ce qui existe (HANDOFF, `scripts/dev_seed.py`, `web/package.json`, `verify_e2.sh`/`verify_e3.sh`).
Si une commande ici ne correspond plus au dépôt, c'est le dépôt qui a raison : corriger ce fichier.

## 1. Prérequis

Python 3.11 ou plus (testé en 3.12 et 3.14), Node.js 22, PostgreSQL 16 (Docker ou installation locale).

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
cd web && npm ci
```

## 2. Base de développement et données

```bash
export VORPAL_MASTER_KEY="$(python -c 'from vorpal.plateforme.security.secrets import generate_master_key as g; print(g("dev"))')"
export VORPAL_CONTROL_DATABASE_URL=postgresql://vorpal:vorpal_dev@127.0.0.1:5432/vorpal_dev
export VORPAL_ADMIN_DATABASE_URL=$VORPAL_CONTROL_DATABASE_URL
python scripts/dev_seed.py --init-dev-database --credentials-file identifiants.json   # première fois
python scripts/dev_seed.py                                                             # remise à zéro ensuite
```

- La base doit s'appeler `*_dev` ou `*_e2e` ; le script pose le marqueur `vorpal:development` et refuse toute autre base.
- **Gardez la même `VORPAL_MASTER_KEY`** tant que la base existe : les secrets des bases d'entreprise sont chiffrés avec
  elle. Avec une autre clé, les routes qui ouvrent une entreprise répondent 503 (`tenant_credentials_unreadable` : « Les données de l’entreprise sont
  momentanément inaccessibles »). Pour repartir de zéro : supprimer la base de contrôle ET les bases/rôles
  `vorpal_<entreprise>` (ou `docker compose down -v`).
- Entreprises : `acme` (Ventes et Stock), `beta` (Ventes et Stock), `gamma` (Stock seulement, **sans Ventes**).
- Mot de passe commun et comptes `<cas>@dev.vorpal.test` : voir `scripts/dev_seed.py` (`DEV_PASSWORD`, liste `USERS`) ou le
  fichier d'identifiants (il contient aussi les secrets TOTP : ne pas le commiter). Comptes utiles : `admin` (Acme),
  `multi` (Acme lecteur + Beta administrateur), `coq-bascule` (Acme + Gamma), `sans-entreprise`, `proprietaire-acme`
  (doit enrôler la 2FA : écran bloquant). Les comptes `coq-*` servent aux parcours de la coquille, un par test.

- Parcours Ventes (E4d) : `ventes-j1`, `ventes-liste`, `ventes-clavier`, `ventes-en` (Acme), `ventes-iso` (Acme + Beta),
  `ventes-vide`, `ventes-lecture` (Beta, gardée sans données). Fichier : `web/e2e/ventes-j1.spec.ts`. Le script remet
  aussi les abonnements de développement à « actif ».

## 3. Lancer l'application

```bash
# terminal 1, à la racine (variables ci-dessus exportées)
python -m uvicorn --factory vorpal.plateforme.api.bootstrap:create_app_from_environ --host 127.0.0.1 --port 8000
# terminal 2
cd web && npm run dev        # http://127.0.0.1:5173
```

Le navigateur parle à Vite, qui relaie `/api`, `/healthz` et `/readyz` vers l'API (`VORPAL_API_URL`, défaut
`http://127.0.0.1:8000`) : même origine, cookie de session `__Host-` sans CORS. Port de Vite : `VORPAL_WEB_PORT`.

## 4. Vérifier

| Quoi | Commande |
|---|---|
| Tout (front, Python, navigateur), journal `verify_e3.log` | `bash verify_e3.sh /chemin/du/depot` |
| Front seul / Python seul / navigateur seul | `--front-only` / `--python-only` / `--e2e-only` (`--skip-e2e` pour tout sauf le navigateur) |
| Tests front | `cd web && npm test` |
| Types, lint, thème, contrat d'API | `npm run typecheck`, `npm run lint`, `npm run theme:check`, `npm run api:check` |
| Régénérer thème / types d'API | `npm run theme` / `python web/tools/export_openapi_front.py && npm run api` |
| Tests Python | `VORPAL_TEST_DATABASE_URL=postgresql://vorpal:vorpal_dev@127.0.0.1:5432/vorpal_test python -m pytest` (sans cette variable, les tests PostgreSQL sont ignorés) |
| Qualité Python | `ruff check .` ; `mypy vorpal` |

Parcours navigateur (Playwright) : `verify_e3.sh` démarre une base PostgreSQL jetable (Docker, port 55432) ou utilise
`VORPAL_E2E_DATABASE_URL` (nom en `_e2e`, droits d'administration ; avec `VORPAL_MASTER_KEY` si la base existe déjà),
pose les données, lance l'API (port 8100) et Vite (port 5174), puis arrête tout, même en cas d'échec. Navigateur :
`cd web && npx playwright install chromium` (sous Linux, `sudo npx playwright install-deps chromium` peut être
nécessaire), ou `VORPAL_E2E_CHROMIUM` (+ `VORPAL_E2E_CHROMIUM_ARGS`).

Règles des parcours : un compte de développement par test ; le test de blocage (`zz-blocage.spec.ts`) bloque l'adresse
pendant une minute et doit rester le dernier fichier.

## 5. Ajouter un écran à la coquille

1. Créer l'écran (clés i18n FR et EN, aucune chaîne en dur : le test `hardcoded` l'impose).
2. Ajouter une ligne dans `web/src/app/screens.tsx` : `{ path, titleKey: "<domaine>.<écran>.title", element }`.
3. Si l'écran est une entrée de menu d'un module, sa route doit figurer dans `navigation` du catalogue du module
   (`vorpal/plateforme/data/modules_catalog.json`) et le rôle doit détenir la permission `*.view` du module.
4. Compléter les tests (Vitest, et un parcours Playwright dont le fichier se trie avant `zz-blocage.spec.ts`).

---

## Annexe : lancement rapide avec la base Docker jetable (notes E2)

## Lancer Vorpal en développement (page de connexion, brique E2)

Deux terminaux : l'API (terminal 1) et le serveur web (terminal 2). Prérequis : Docker, Python (venv `.venv`), Node.js 22.

### Terminal 1 : base, données et API

```bash
cd ~/Downloads/"vorpal erp"
source .venv/bin/activate

## PostgreSQL 16 jetable (port 55432, ne touche pas au docker-compose.yml principal)
docker compose -f web/e2e/docker-compose.e2e.yml up -d --wait

## Configuration : la clé maître est générée pour cette session
export VORPAL_MASTER_KEY="$(python -c 'from vorpal.plateforme.security.secrets import generate_master_key as g; print(g("dev"))')"
export VORPAL_CONTROL_DATABASE_URL=postgresql://vorpal:vorpal_e2e@127.0.0.1:55432/vorpal_e2e
export VORPAL_ADMIN_DATABASE_URL=$VORPAL_CONTROL_DATABASE_URL

## Données de développement (une seule fois : crée le marqueur, les entreprises et les comptes)
python scripts/dev_seed.py --init-dev-database --credentials-file /tmp/identifiants.json

## API protégée sur http://127.0.0.1:8000
uvicorn --factory vorpal.plateforme.api.bootstrap:create_app_from_environ --host 127.0.0.1 --port 8000
```

### Terminal 2 : serveur web

```bash
cd ~/Downloads/"vorpal erp"/web
npm run dev
```

Ouvrir http://127.0.0.1:5173/ (le serveur web relaie `/api` vers l'API sur le port 8000).

### Comptes de développement

- Mot de passe commun : `Vorpal-Dev-2026!x`
- Comptes : `<cas>@dev.vorpal.test` (par exemple `lecteur@`, `admin@`, `multi@` pour deux entreprises).
- Le mot de passe temporaire et les secrets TOTP sont affichés par `dev_seed.py` et écrits dans `/tmp/identifiants.json`.

### Remarques

- La clé `VORPAL_MASTER_KEY` doit rester la même entre les données de développement et l'API : les accès aux bases des
  entreprises sont chiffrés avec elle. Si vous relancez l'API dans un autre terminal, réexportez la même clé, ou remettez
  tout à zéro avec `python scripts/dev_seed.py` (nouvelle clé exportée avant).
- Remettre les données à zéro : `python scripts/dev_seed.py` (refuse une base sans le marqueur `vorpal:development`).
- Parcours complet automatisé (base, API, web, Playwright) : `bash ~/Downloads/vorpal_e2_delivery/verify_e2.sh "$PWD"`.

### Arrêt

```bash
## Ctrl+C dans chaque terminal, puis :
docker compose -f web/e2e/docker-compose.e2e.yml down -v
```
