#!/usr/bin/env bash
# Installation d'un VPS Ubuntu 24.04 neuf (G6). Relançable sans rien détruire (D-7).
# Usage : sudo VORPAL_DOMAINE=app.exemple.cd bash deploy/installer-vps.sh
set -euo pipefail
DEPLOY="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
ROOT="$(dirname "$DEPLOY")"
[ "$(id -u)" = 0 ] || { echo "Lancez avec sudo." >&2; exit 1; }
. /etc/os-release
[ "${ID:-}:${VERSION_ID:-}" = "ubuntu:24.04" ] || echo "ATTENTION : prévu pour Ubuntu 24.04 (ici ${PRETTY_NAME:-inconnu})." >&2
[ -f /etc/vorpal/vorpal.env ] || [ -n "${VORPAL_DOMAINE:-}" ] \
  || { echo "Indiquez VORPAL_DOMAINE=app.exemple.cd" >&2; exit 1; }

echo "== Paquets"
export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get install -y -q docker.io docker-compose-v2 docker-buildx openssl ufw rsync cron
systemctl enable --now docker cron

echo "== Heure UTC, mémoire d'échange"
timedatectl set-timezone UTC
if [ "$(awk '/MemTotal/{print $2}' /proc/meminfo)" -lt 2000000 ] && [ -z "$(swapon --show --noheadings)" ]; then
  # La construction du front a besoin de mémoire sur un petit VPS.
  fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile >/dev/null && swapon /swapfile
  grep -q '^/swapfile ' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

echo "== Pare-feu"
# Le port SSH réel est ouvert AVANT d'activer le pare-feu.
for port in $(sshd -T 2>/dev/null | awk '$1=="port"{print $2}'); do ufw allow "$port/tcp" >/dev/null; done
ufw allow OpenSSH >/dev/null 2>&1 || true
ufw allow 80/tcp >/dev/null; ufw allow 443/tcp >/dev/null; ufw allow 443/udp >/dev/null
ufw --force enable >/dev/null

echo "== Vorpal"
bash "$DEPLOY/vorpal.sh" installer
ln -sfn "$ROOT" /opt/vorpal-current 2>/dev/null || true
ln -sfn /opt/vorpal-current/deploy/vorpal.sh /usr/local/bin/vorpal
chmod +x "$DEPLOY/vorpal.sh"
cat > /etc/cron.d/vorpal <<'CRON'
# Abonnements, sauvegarde de la base de contrôle, alertes (après les tâches du worker).
30 4 * * * root /usr/local/bin/vorpal taches-quotidiennes 2>&1 | logger -t vorpal
CRON
echo "Terminé. Suite : docs/INSTALLATION.md, étape « Après l'installation »."
