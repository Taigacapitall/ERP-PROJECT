#!/usr/bin/env bash
# Installation complète dans des conteneurs jetables, sur des ports d'essai (G6). Rien d'autre n'est touché.
# Utilisé par verify_g6.sh et par la CI. Usage : bash deploy/essai-local.sh
set -uo pipefail
DEPLOY="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
tmp="$(mktemp -d "${TMPDIR:-/tmp}/vorpal-essai.XXXXXX")"
export VORPAL_ETC="$tmp/etc" VORPAL_STATE="$tmp/etat" VORPAL_PROJET="vorpal-essai" VORPAL_VERSION="essai-a"
export VORPAL_DOMAINE="https://localhost" VORPAL_OFFSITE_HOST_DIR="$tmp/hors"
export VORPAL_HTTP_PORT="${VORPAL_ESSAI_HTTP:-18080}" VORPAL_HTTPS_PORT="${VORPAL_ESSAI_HTTPS:-18443}"
base="https://localhost:$VORPAL_HTTPS_PORT"
v() { bash "$DEPLOY/vorpal.sh" "$@"; }
get() { curl -sk --max-time 20 "$@"; }
failures=0
exec </dev/null  # aucun terminal : les sorties capturées ne contiennent pas de retour chariot
step() { echo; echo "== $1"; }
check() { if "${@:2}" >/dev/null 2>&1; then echo "  ok    $1"; else echo "  ÉCHEC $1"; failures=$((failures+1)); fi; }
stop() { echo "ARRÊT : $1" >&2; exit 1; }

cleanup() {
  local code=$?
  if [ -f "$VORPAL_ETC/vorpal.env" ]; then
    [ "$code" = 0 ] || v compose logs --tail 30 >&2
    # Les fichiers des conteneurs n'appartiennent pas à l'utilisateur : effacés depuis un conteneur.
    docker run --rm --user 0 -v "$tmp:/t" "vorpal-app:essai-a" rm -rf /t/hors >/dev/null 2>&1
    v compose down -v --remove-orphans >/dev/null 2>&1
  fi
  docker image rm vorpal-app:essai-a vorpal-app:essai-b vorpal-proxy:essai-a vorpal-proxy:essai-b >/dev/null 2>&1
  rm -rf "$tmp"
}
trap cleanup EXIT

command -v docker >/dev/null && docker compose version >/dev/null 2>&1 || stop "docker et « docker compose » sont nécessaires."
docker volume inspect vorpal-essai_pgdata >/dev/null 2>&1 \
  && stop "un essai précédent existe : docker compose -p vorpal-essai down -v"
mkdir -p "$tmp/hors" && touch "$tmp/hors/.vorpal-hors-serveur" && chmod 777 "$tmp/hors"
chmod 755 "$tmp"

step "1. Installation sur base vierge"
v installer || stop "installation en échec"

step "2. HTTPS et en-têtes"
headers() { get -D - -o /dev/null "$base$1" | tr -d '\r'; }
check "accueil en HTTPS (200)"             test "$(get -o /dev/null -w '%{http_code}' "$base/")" = 200
check "HTTP redirigé vers HTTPS"           test "$(get -o /dev/null -w '%{http_code}' "http://localhost:$VORPAL_HTTP_PORT/")" = 308
check "index.html 200 sans redirection"    test "$(get -o /dev/null -w '%{http_code}' "$base/index.html")" = 200
check "index.html : no-cache"              grep -qi '^cache-control: no-cache' <<<"$(headers /index.html)"
check "sw.js : no-cache"                   grep -qi '^cache-control: no-cache' <<<"$(headers /sw.js)"
check "manifeste : type"                   grep -qi '^content-type: application/manifest+json' <<<"$(headers /manifest.webmanifest)"
check "HSTS"                               grep -qi '^strict-transport-security' <<<"$(headers /)"
asset="$(get "$base/" | grep -o '/assets/[^"]*\.js' | head -n 1)"
check "assets : immutable"                 grep -qi 'immutable' <<<"$(headers "$asset")"
check "asset absent : 404"                 test "$(get -o /dev/null -w '%{http_code}' "$base/assets/absent.js")" = 404
check "/metrics fermé au public"           test "$(get -o /dev/null -w '%{http_code}' "$base/metrics")" = 404
check "/readyz prêt"                       test "$(get -o /dev/null -w '%{http_code}' "$base/readyz")" = 200
published() { docker inspect -f '{{range $p, $b := .NetworkSettings.Ports}}{{if $b}}{{$p}} {{end}}{{end}}' "$(v compose ps -q "$1")"; }
check "PostgreSQL non publié"              test -z "$(published db)"
check "API non publiée"                    test -z "$(published api)"

step "3. Entreprise, double authentification, connexion"
created="$(v entreprise creer essai "Entreprise d'essai" --courriel patron@essai.cd --admin Patron)" || stop "création en échec : $created"
password="$(sed -n 's/^Mot de passe temporaire (une seule fois) : //p' <<<"$created")"
secret="$(v compose exec -T api python - <<'PY' | sed -n 's/^SECRET=//p'
import os, sys
sys.path.insert(0, "/app/scripts")
import g6_entreprise
from vorpal.plateforme.security.clock import utc_now
from vorpal.plateforme.security.totp import totp_code
seen = []
ask = lambda _: totp_code(seen[0].split(": ")[1], utc_now())
code = g6_entreprise.main(["2fa", "patron@essai.cd"], ask=ask, out=seen.append)
if code == 0:
    print("SECRET=" + seen[0].split(": ")[1])
PY
)"
check "2FA activée" test -n "$secret"
# Code de la période suivante : celui de l'activation ne peut pas resservir.
code="$(python3 - "$secret" <<'PY'
import base64, hashlib, hmac, struct, sys, time
s = sys.argv[1].upper(); key = base64.b32decode(s + "=" * (-len(s) % 8))
d = hmac.new(key, struct.pack(">Q", int(time.time()) // 30 + 1), hashlib.sha1).digest()
o = d[-1] & 15; print(f"{(struct.unpack('>I', d[o:o+4])[0] & 0x7fffffff) % 1000000:06d}")
PY
)"
login="$(get -D "$tmp/entetes" -H 'Content-Type: application/json' -d "{\"email\":\"patron@essai.cd\",\"password\":\"$password\",\"totp_code\":\"$code\"}" "$base/api/v1/auth/login")"
check "connexion avec 2FA"                 grep -q '"must_enroll_2fa":false' <<<"$login"
check "cookie __Host-"                     grep -qi '^set-cookie: __Host-' "$tmp/entetes"

step "4. Sauvegarde et vérification par le worker"
wait_status() {  # wait_status STATUT
  for _ in $(seq 1 45); do
    v compose exec -T worker python scripts/g3_backup.py lister essai 2>/dev/null | grep -qw "$1" && return 0
    sleep 2
  done
  return 1
}
v compose exec -T worker python -m vorpal.plateforme.jobs enqueue backup.company --company essai >/dev/null
check "sauvegarde faite par le worker"     wait_status 'terminee\|verifiee'
v compose exec -T worker python -m vorpal.plateforme.jobs enqueue backup.verify --company essai >/dev/null
check "restauration vérifiée par le worker" wait_status verifiee
check "copie hors serveur présente"        test -n "$(v compose exec -T worker find /mnt/hors-serveur -name '*.vbk')"

step "5. Relance de l'installation"
before="$(sha256sum "$VORPAL_ETC/vorpal.env")"
check "installation relancée"              v installer
check "secrets inchangés"                  test "$before" = "$(sha256sum "$VORPAL_ETC/vorpal.env")"
check "entreprise conservée"               grep -q '^essai ' <<<"$(v entreprise lister)"

step "6. Arrêt complet puis redémarrage"
v compose stop >/dev/null 2>&1; v compose start >/dev/null 2>&1
ready() { for _ in $(seq 1 45); do [ "$(get -o /dev/null -w '%{http_code}' "$base/readyz")" = 200 ] && return 0; sleep 2; done; return 1; }
check "service revenu"                     ready
check "worker en marche"                   grep -q worker <<<"$(v compose ps --status running --services)"
check "redémarrage automatique demandé"    test "$(docker inspect -f '{{.HostConfig.RestartPolicy.Name}}' "$(v compose ps -q worker)")" = unless-stopped

step "7. Mise à jour et migrations"
revision() { v compose exec -T api python scripts/g6_migrer.py --revision 2>/dev/null; }
check "mise à jour (sauvegarde vérifiée, migrations, redémarrage)" env VORPAL_VERSION=essai-b bash "$DEPLOY/vorpal.sh" maj
check "version courante : essai-b"         test "$(cat "$VORPAL_ETC/version")" = essai-b
check "entreprise conservée"               grep -q '^essai ' <<<"$(v entreprise lister)"
check "retour à la version précédente"     v revenir
# Montée depuis la révision précédente. Le code précédent n'est pas simulé : seule la base recule.
head_revision="$(revision)"
v compose exec -T api python -c "
import os
from sqlalchemy import create_engine
from vorpal.plateforme.control import migrate
migrate.downgrade(create_engine(os.environ['VORPAL_CONTROL_DATABASE_URL']), '-1')" >/dev/null || stop "retour d'une migration impossible"
check "base ramenée à la révision d'avant" test "$(revision)" != "$head_revision"
check "migration de la base de contrôle"   v compose run --rm -T api python scripts/g6_migrer.py
check "migration des bases d'entreprise"   v compose run --rm -T api python scripts/d7_migrate_tenants.py
check "révision la plus récente"           test "$(revision)" = "$head_revision"

step "8. Base de contrôle : sauvegarde et restauration"
check "sauvegarde essayée et copiée"       v sauvegarde-controle
file="$(ls -t "$VORPAL_STATE"/controle/*.enc 2>/dev/null | head -n 1)"
check "restauration"                       bash -c "echo OUI | bash '$DEPLOY/vorpal.sh' restaurer-controle '$file'"
check "entreprise retrouvée"               grep -q '^essai ' <<<"$(v entreprise lister)"
check "tâches quotidiennes (cron)"         v taches-quotidiennes

if [ -n "${VORPAL_ESSAI_MESURE:-}" ]; then step "9. Mesure mémoire"; bash "$DEPLOY/mesure.sh"; fi

echo
if [ "$failures" = 0 ]; then echo "ESSAI LOCAL : réussi"; else echo "ESSAI LOCAL : $failures contrôle(s) en échec"; exit 1; fi
