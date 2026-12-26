#!/usr/bin/env bash
# Mesure de la mémoire sur le serveur (G6). Lecture seule. Usage : sudo bash mesure.sh
# Affiche un tableau Markdown à recopier dans docs/INSTALLATION.md.
set -euo pipefail
DEPLOY="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
v() { bash "$DEPLOY/vorpal.sh" "$@"; }
N=10

mo() {  # mémoire d'un service en Mio, vue par Docker
  docker stats --no-stream --format '{{.MemUsage}}' "$(v compose ps -q "$1")" | awk '{
    x=$1; u=x; sub(/[0-9.]+/,"",u); sub(/[A-Za-z]+$/,"",x)
    if (u=="GiB") x*=1024; else if (u=="KiB") x/=1024; else if (u=="B") x/=1048576
    printf "%.1f", x }'
}
calc() { awk "BEGIN{printf \"%.1f\", $1}"; }

db0="$(mo db)"; api="$(mo api)"; worker="$(mo worker)"; proxy="$(mo proxy)"
echo "| Mesure | Valeur (Mio) |"
echo "|---|---|"
echo "| PostgreSQL au repos | $db0 |"
echo "| API au repos | $api |"
echo "| Worker au repos | $worker |"
echo "| Proxy au repos | $proxy |"
echo "| Total des services au repos | $(calc "$db0+$api+$worker+$proxy") |"

# Connexions : ouvertes depuis le worker, pour ne compter que le serveur PostgreSQL côté « db ».
for _ in $(seq 1 $N); do
  v compose exec -T worker sh -c 'psql -q "$VORPAL_ADMIN_DATABASE_URL" -c "SELECT count(*) FROM pg_attribute" -c "SELECT pg_sleep(20)"' >/dev/null 2>&1 &
done
sleep 8; db1="$(mo db)"; wait
echo "| Par connexion PostgreSQL (moyenne sur $N) | $(calc "($db1-$db0)/$N") |"

out="$(mktemp)"; db2="$(mo db)"
v compose exec -T api python scripts/g6_mesure.py --entreprises 5 --secondes 20 > "$out" 2>"$out.err" &
for _ in $(seq 1 60); do grep -q OUVERTES "$out" && break; sleep 1; done
db3="$(mo db)"; wait
read -r _ count _ python_mo < <(grep OUVERTES "$out") || { echo "| Par entreprise | mesure impossible |"; tail -n 15 "$out.err" >&2; exit 1; }
rm -f "$out" "$out.err"
if [ "$count" -gt 0 ]; then
  echo "| Par entreprise ouverte, côté API (sur $count) | $(calc "$python_mo/$count") |"
  echo "| Par entreprise ouverte, côté PostgreSQL | $(calc "($db3-$db2)/$count") |"
else
  echo "| Par entreprise | aucune entreprise active : créez-en une puis relancez |"
fi
echo "| Mémoire totale de la machine | $(awk '/MemTotal/{printf "%.0f", $2/1024}' /proc/meminfo) |"
echo "| Mémoire disponible | $(awk '/MemAvailable/{printf "%.0f", $2/1024}' /proc/meminfo) |"
