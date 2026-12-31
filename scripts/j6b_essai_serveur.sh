#!/usr/bin/env bash
# J6b : vrai serveur + code de licence du bureau. Base JETABLE dont le nom finit par _e2e.
# Usage : VORPAL_CONTROL_DATABASE_URL=postgresql://…/xxx_e2e bash scripts/j6b_essai_serveur.sh
set -euo pipefail
cd "$(dirname "$0")/.."
: "${VORPAL_CONTROL_DATABASE_URL:?base *_e2e jetable requise}"
export VORPAL_ADMIN_DATABASE_URL="$VORPAL_CONTROL_DATABASE_URL"
export VORPAL_MASTER_KEY="$(python -c 'from vorpal.plateforme.security.secrets import generate_master_key as g; print(g("essai"))')"
tmp="$(mktemp -d)"; api=""
trap '[ -n "$api" ] && kill "$api" 2>/dev/null; rm -rf "$tmp"' EXIT
export J6B_CLE_PUBLIQUE="$(python scripts/j6_licence.py keygen --sortie "$tmp/licence.pem" | sed -n 's/^VORPAL_LICENCE_PUBLIC_KEY=//p')"
export VORPAL_LICENCE_PRIVATE_KEY_FILE="$tmp/licence.pem"
python scripts/dev_seed.py --init-dev-database --credentials-file "$tmp/ids.json" >/dev/null
export J6B_EMAIL="$(python -c 'import json,sys; print(json.load(open(sys.argv[1]))["users"]["admin"]["email"])' "$tmp/ids.json")"
export J6B_MOT_DE_PASSE="$(python -c 'import json,sys; print(json.load(open(sys.argv[1]))["password"])' "$tmp/ids.json")"
export J6B_SERVEUR=http://127.0.0.1:8137
python -m uvicorn --factory vorpal.plateforme.api.bootstrap:create_app_from_environ --host 127.0.0.1 --port 8137 >"$tmp/api.log" 2>&1 &
api=$!
for _ in $(seq 1 60); do curl -sf "$J6B_SERVEUR/readyz" >/dev/null && break; sleep 1; done
curl -sf "$J6B_SERVEUR/readyz" >/dev/null || { cat "$tmp/api.log"; exit 1; }
cd desktop/src-tauri
cargo test --locked --test serveur_reel -- --ignored --nocapture
