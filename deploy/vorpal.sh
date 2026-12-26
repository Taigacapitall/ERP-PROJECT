#!/usr/bin/env bash
# Exploitation du serveur Vorpal (G6). Sur le VPS : « sudo vorpal <commande> ».
#   installer                 construit et démarre (relançable sans perte)
#   maj                       sauvegarde vérifiée, migrations, redémarrage
#   revenir                   relance la version précédente du code
#   entreprise ...            creer | 2fa | motdepasse | lister
#   support ... | abonnement ...   scripts C5 et C7
#   sauvegarde-controle       base de contrôle : chiffre, essaie, copie hors serveur
#   restaurer-controle FICHIER
#   taches-quotidiennes       (lancé par cron)
#   etat | journaux [service] | compose ... | secrets
set -euo pipefail

DEPLOY="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
ROOT="$(dirname "$DEPLOY")"
ETC="${VORPAL_ETC:-/etc/vorpal}"
ENVF="$ETC/vorpal.env"
STATE="${VORPAL_STATE:-/var/lib/vorpal}"
PROJECT="${VORPAL_PROJET:-vorpal}"

die() { echo "ERREUR : $*" >&2; exit 1; }
value() { sed -n "s/^$1=//p" "$ENVF" | tail -n 1; }
random() { openssl rand -hex 32; }

new_version() {
  if [ -n "${VORPAL_VERSION:-}" ]; then echo "$VORPAL_VERSION"
  elif [ -f "$ROOT/VERSION" ]; then cat "$ROOT/VERSION"
  else git -C "$ROOT" rev-parse --short HEAD 2>/dev/null || echo local; fi
}
running_version() { cat "$ETC/version" 2>/dev/null || new_version; }

dc() {  # dc VERSION args...
  local version="$1"; shift
  [ -f "$ENVF" ] || die "configuration absente ($ENVF) : lancez l'installation."
  VORPAL_VERSION="$version" VORPAL_ENV_FILE="$ENVF" VORPAL_INITDB_DIR="$ETC/initdb" \
    docker compose -p "$PROJECT" --env-file "$ENVF" -f "$DEPLOY/compose.prod.yml" \
      ${VORPAL_COMPOSE_EXTRA:+-f "$VORPAL_COMPOSE_EXTRA"} "$@"
}
now() { dc "$(running_version)" "$@"; }

# D-4 et D-7 : secrets créés une seule fois, jamais réécrits.
secrets() {
  command -v openssl >/dev/null || die "openssl est absent."
  if [ -f "$ENVF" ]; then echo "Configuration conservée : $ENVF"; return 0; fi
  if command -v docker >/dev/null && docker volume inspect "${PROJECT}_pgdata" >/dev/null 2>&1; then
    die "des données existent (volume ${PROJECT}_pgdata) mais $ENVF est absent. Remettez votre copie du fichier : de nouveaux secrets rendraient les sauvegardes illisibles."
  fi
  local domain="${VORPAL_DOMAINE:-}" db_password
  [ -n "$domain" ] || die "indiquez le nom de domaine : VORPAL_DOMAINE=app.exemple.cd"
  [[ "$domain" =~ ^(https://)?[A-Za-z0-9.-]+$ ]] || die "nom de domaine invalide : $domain"
  db_password="$(random)"
  install -d -m 700 "$ETC"
  ( umask 077
    cat > "$ENVF.tmp" <<CONF
# Secrets du serveur Vorpal. À COPIER HORS DU SERVEUR : sans ce fichier, les sauvegardes sont illisibles.
VORPAL_SITE_ADDRESS=$domain
POSTGRES_PASSWORD=$(random)
VORPAL_DB_PASSWORD=$db_password
VORPAL_MASTER_KEY=g1:$(openssl rand -base64 32)
VORPAL_METRICS_TOKEN=$(random)
VORPAL_CONTROL_BACKUP_PASSPHRASE=$(random)
VORPAL_CONTROL_DATABASE_URL=postgresql+psycopg://vorpal_admin:$db_password@db:5432/vorpal_control
VORPAL_ADMIN_DATABASE_URL=postgresql://vorpal_admin:$db_password@db:5432/vorpal_control
VORPAL_BACKUP_DIR=/var/lib/vorpal/sauvegardes
VORPAL_BACKUP_OFFSITE_DIR=/mnt/hors-serveur
VORPAL_OFFSITE_HOST_DIR=${VORPAL_OFFSITE_HOST_DIR:-/mnt/vorpal-hors-serveur}
VORPAL_DISK_PATH=/var/lib/vorpal/sauvegardes
PG_SHARED_BUFFERS=64MB
# Réglages C3, à ajuster après la mesure de la mémoire (deploy/mesure.sh).
VORPAL_TENANT_MAX_CONTEXTS=6
VORPAL_TENANT_MAX_CONNECTIONS=40
# Alertes (G5) : renseignez l'une des deux voies, voir docs/OBSERVABILITE.md.
#VORPAL_ALERT_WEBHOOK_URL=
#VORPAL_ALERT_SMTP_HOST=
# Ports (ne changez que si 80 et 443 sont déjà pris).
VORPAL_HTTP_PORT=${VORPAL_HTTP_PORT:-80}
VORPAL_HTTPS_PORT=${VORPAL_HTTPS_PORT:-443}
CONF
  )
  mv "$ENVF.tmp" "$ENVF"
  echo "Secrets créés : $ENVF"
}

wait_ready() {  # wait_ready VERSION
  for _ in $(seq 1 90); do
    dc "$1" exec -T api python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8000/readyz', timeout=3)" \
      >/dev/null 2>&1 && { echo "Service prêt."; return 0; }
    sleep 2
  done
  dc "$1" logs --tail 40 api db >&2
  return 1
}

prepare_dirs() {
  install -d -m 755 "$ETC/initdb"
  install -m 755 "$DEPLOY/postgres/10-vorpal.sh" "$ETC/initdb/10-vorpal.sh"
  chmod 755 "$ETC/initdb"
  install -d -m 700 "$STATE/controle"
}

migrate() {  # migrate VERSION : base de contrôle puis bases d'entreprise
  dc "$1" run --rm -T api python scripts/g6_migrer.py
  dc "$1" run --rm -T api python scripts/d7_migrate_tenants.py
}

installer() {
  local version; version="$(new_version)"
  if [ -f "$ETC/version" ] && [ "$(cat "$ETC/version")" != "$version" ]; then
    die "une autre version est installée : utilisez « maj » (sauvegarde avant changement)."
  fi
  secrets
  prepare_dirs
  local offsite; offsite="$(value VORPAL_OFFSITE_HOST_DIR)"
  [ -d "$offsite" ] || install -d -m 700 -o 10001 -g 10001 "$offsite"
  dc "$version" build
  dc "$version" up -d --wait db
  migrate "$version"
  dc "$version" up -d
  wait_ready "$version" || die "le service ne répond pas (journaux ci-dessus)."
  echo "$version" > "$ETC/version"
  echo "Installé (version $version). Copiez maintenant $ENVF hors du serveur."
}

control_backup() {
  local version pass stamp file offsite
  version="$(running_version)"; pass="$(value VORPAL_CONTROL_BACKUP_PASSPHRASE)"
  stamp="$(date -u +%Y%m%dT%H%M%SZ)"; file="$STATE/controle/controle-$stamp.dump.enc"
  install -d -m 700 "$STATE/controle"
  ( umask 077
    dc "$version" exec -T db pg_dump -U postgres -Fc vorpal_control \
      | PASS="$pass" openssl enc -aes-256-cbc -pbkdf2 -salt -pass env:PASS > "$file.partiel" )
  mv "$file.partiel" "$file"
  # Essai : restauration dans une base jetable.
  dc "$version" exec -T db dropdb -U postgres --if-exists vb_essai_controle
  dc "$version" exec -T db createdb -U postgres vb_essai_controle
  PASS="$pass" openssl enc -d -aes-256-cbc -pbkdf2 -pass env:PASS < "$file" \
    | dc "$version" exec -T db pg_restore -U postgres --no-owner --exit-on-error -d vb_essai_controle
  dc "$version" exec -T db dropdb -U postgres vb_essai_controle
  echo "Base de contrôle sauvegardée et essayée : $file"
  find "$STATE/controle" -name 'controle-*.dump.enc' -mtime +14 -delete
  offsite="$(value VORPAL_OFFSITE_HOST_DIR)"
  [ -f "$offsite/.vorpal-hors-serveur" ] \
    || die "copie hors serveur NON faite : $offsite n'est pas monté (voir docs/INSTALLATION.md)."
  install -d -m 700 "$offsite/controle"
  cp "$file" "$offsite/controle/"
  echo "Copie hors serveur faite."
}

restore_control() {
  local file="${1:?Usage : restaurer-controle FICHIER}" version pass old answer
  [ -f "$file" ] || die "fichier absent : $file"
  version="$(running_version)"; pass="$(value VORPAL_CONTROL_BACKUP_PASSPHRASE)"
  old="vorpal_control_avant_$(date -u +%Y%m%d%H%M%S)"
  read -r -p "Remplacer la base de contrôle (l'ancienne est conservée) ? Tapez OUI : " answer
  [ "$answer" = OUI ] || die "abandon."
  # Tout est vérifié avant de toucher à la base en service.
  PASS="$pass" openssl enc -d -aes-256-cbc -pbkdf2 -pass env:PASS < "$file" \
    | dc "$version" exec -T db pg_restore --list >/dev/null || die "fichier illisible : rien n'a changé."
  dc "$version" stop api worker
  dc "$version" exec -T db psql -q -U postgres -v ON_ERROR_STOP=1 -d postgres \
    -c "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname='vorpal_control'" \
    -c "ALTER DATABASE vorpal_control RENAME TO $old" \
    -c "CREATE DATABASE vorpal_control OWNER vorpal_admin" \
    -c "REVOKE ALL ON DATABASE vorpal_control FROM PUBLIC" >/dev/null
  PASS="$pass" openssl enc -d -aes-256-cbc -pbkdf2 -pass env:PASS < "$file" \
    | dc "$version" exec -T db pg_restore -U postgres --exit-on-error -d vorpal_control
  dc "$version" up -d
  wait_ready "$version" || die "le service ne répond pas ; l'ancienne base est $old."
  echo "Base de contrôle restaurée. Ancienne base conservée : $old"
}

update() {
  local old new
  [ -f "$ETC/version" ] || die "rien n'est installé : utilisez « installer »."
  old="$(cat "$ETC/version")"; new="$(new_version)"
  [ "$old" != "$new" ] || { echo "Version $new déjà installée."; return 0; }
  prepare_dirs
  echo "== 1/4 Construction de la version $new (le service reste en ligne)"
  dc "$new" build
  echo "== 2/4 Sauvegarde vérifiée (D-6)"
  control_backup
  dc "$old" exec -T worker python scripts/g3_backup.py sauvegarder --toutes
  dc "$old" exec -T worker python scripts/g4_restore.py verifier --toutes
  echo "== 3/4 Arrêt et migrations"
  dc "$old" stop api worker
  if ! migrate "$new"; then
    dc "$old" up -d --no-build
    die "migration en échec : la version $old a été relancée."
  fi
  echo "== 4/4 Redémarrage et contrôle"
  dc "$new" up -d --no-build
  if ! wait_ready "$new"; then
    echo "$old" > "$ETC/version-precedente"; echo "$new" > "$ETC/version"
    die "la version $new ne répond pas. Lancez « vorpal revenir » (voir docs/INSTALLATION.md)."
  fi
  local prior; prior="$(cat "$ETC/version-precedente" 2>/dev/null || true)"
  echo "$old" > "$ETC/version-precedente"; echo "$new" > "$ETC/version"
  # Disque : on ne garde que la version courante et la précédente.
  if [ -n "$prior" ] && [ "$prior" != "$old" ] && [ "$prior" != "$new" ]; then
    docker image rm "vorpal-app:$prior" "vorpal-proxy:$prior" >/dev/null 2>&1 || true
  fi
  [ -L /opt/vorpal-current ] && ln -sfn "$ROOT" /opt/vorpal-current
  echo "Mise à jour faite : $old → $new"
}

revert() {
  local previous
  previous="$(cat "$ETC/version-precedente" 2>/dev/null)" || die "aucune version précédente."
  docker image inspect "vorpal-app:$previous" >/dev/null 2>&1 || die "image $previous absente."
  dc "$previous" up -d --no-build
  if wait_ready "$previous"; then
    running_version > "$ETC/version-precedente.tmp"
    echo "$previous" > "$ETC/version"; mv "$ETC/version-precedente.tmp" "$ETC/version-precedente"
    echo "Version $previous relancée."
  else
    die "la version $previous ne répond pas : restaurez la base de contrôle d'avant mise à jour."
  fi
}

daily() {
  local status=0
  now exec -T worker python scripts/c7_subscription.py sweep --operateur cron || status=1
  control_backup || status=1
  if grep -qE '^VORPAL_ALERT_(WEBHOOK_URL|SMTP_HOST)=.+' "$ENVF"; then
    now exec -T worker python scripts/g5_status.py --alert --api-url http://api:8000 || status=1
  fi
  return "$status"
}

command="${1:-}"; [ $# -gt 0 ] && shift
# Une commande interactive (2fa) garde le terminal ; un script ou cron n'en a pas.
tty_flag=""; { [ -t 0 ] && [ -t 1 ]; } || tty_flag="-T"
case "$command" in
  secrets) secrets ;;
  installer) installer ;;
  maj) update ;;
  revenir) revert ;;
  entreprise) now exec $tty_flag api python scripts/g6_entreprise.py "$@" ;;
  support) now exec $tty_flag api python scripts/c5_support.py "$@" ;;
  abonnement) now exec $tty_flag api python scripts/c7_subscription.py "$@" ;;
  sauvegarde-controle) control_backup ;;
  restaurer-controle) restore_control "$@" ;;
  taches-quotidiennes) daily ;;
  etat) now ps; now exec -T worker python scripts/g5_status.py --api-url http://api:8000 ;;
  journaux) now logs --tail 100 "$@" ;;
  compose) now "$@" ;;
  *) sed -n '2,12p' "$DEPLOY/vorpal.sh" >&2; exit 2 ;;
esac
