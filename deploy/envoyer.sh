#!/usr/bin/env bash
# Sur le poste de Josh (Kali), depuis le dépôt. Envoi qui REPREND après une coupure.
#   bash deploy/envoyer.sh utilisateur@IP [domaine]   envoie puis installe ou met à jour
#   bash deploy/envoyer.sh --archive-seule            crée seulement le zip dans ~/Downloads
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")/.."
version="$(git rev-parse --short HEAD)"
[ -z "$(git status --porcelain --untracked-files=no)" ] || echo "ATTENTION : seuls les changements commités sont envoyés." >&2
if [ "${1:-}" = "--archive-seule" ]; then
  out="$HOME/Downloads/vorpal-$version.zip"
  git archive --format=zip --add-virtual-file="VERSION:$version" -o "$out" HEAD
  echo "Archive : $out"; exit 0
fi
target="${1:?Usage : bash deploy/envoyer.sh utilisateur@IP [domaine]}"
domain="${2:-}"
[[ -z "$domain" || "$domain" =~ ^[A-Za-z0-9.-]+$ ]] || { echo "Domaine invalide." >&2; exit 1; }
command -v rsync >/dev/null || { echo "Installez rsync : sudo apt install rsync" >&2; exit 1; }
work="$HOME/.cache/vorpal-envoi"; mkdir -p "$work"
archive="$work/vorpal-$version.tar.gz"
# Même commit, même fichier : un envoi interrompu reprend là où il s'est arrêté.
[ -f "$archive" ] || { git archive --format=tar.gz --add-virtual-file="VERSION:$version" -o "$archive.tmp" HEAD && mv "$archive.tmp" "$archive"; }
ssh -t "$target" "command -v rsync >/dev/null || (sudo apt-get update -q && sudo apt-get install -y -q rsync)"
for attempt in 1 2 3 4 5; do
  rsync --partial --append-verify --progress --timeout=60 "$archive" "$target:" && break
  [ "$attempt" != 5 ] || { echo "Envoi impossible. Relancez la même commande : il reprendra." >&2; exit 1; }
  sleep $((attempt * 5))
done
release="/opt/vorpal/releases/$version"
ssh -t "$target" "set -e
sudo mkdir -p $release && sudo tar -xzf ~/vorpal-$version.tar.gz -C $release
if sudo test -f /etc/vorpal/version; then sudo bash $release/deploy/vorpal.sh maj
else sudo VORPAL_DOMAINE='$domain' bash $release/deploy/installer-vps.sh; fi"
