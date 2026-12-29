#!/usr/bin/env bash
# One-command quick start: cluster -> dataset -> catalog -> smoke check.
# Idempotent: safe to re-run; it never re-imports data or re-creates objects.
set -euo pipefail
cd "$(dirname "$0")"

MYSQL_PORT="${FE_QUERY_PORT:-9030}"

echo "==> [1/4] Starting Doris 4.2 FE + BE (apache/doris:fe-4.2.0, be-4.2.0)"
docker compose up -d fe be

echo "==> [2/4] Waiting for FE and BE health checks"
for i in $(seq 1 60); do
  f=$(docker inspect -f '{{.State.Health.Status}}' doris-fe 2>/dev/null || echo starting)
  b=$(docker inspect -f '{{.State.Health.Status}}' doris-be 2>/dev/null || echo starting)
  [ "$f" = healthy ] && [ "$b" = healthy ] && break
  [ "$i" = 60 ] && { echo "ERROR: cluster not healthy after 5 min — see README Troubleshooting"; exit 1; }
  sleep 5
done
echo "    fe=$f be=$b"

echo "==> [3/4] Installing the prebuilt Lance dataset (idempotent)"
docker compose up dataset-installer

echo "==> [4/4] Registering the Lance catalog + smoke query"
mysql -h127.0.0.1 -P"$MYSQL_PORT" -uroot < sql/01_create_catalog.sql > /dev/null
rows=$(mysql -h127.0.0.1 -P"$MYSQL_PORT" -uroot --skip-column-names --batch \
  -e "SELECT COUNT(*) FROM lance_demo.\`default\`.news;")
echo "    lance_demo.default.news rows: $rows"
[ "$rows" = "20000" ] || { echo "ERROR: expected 20000 rows"; exit 1; }

cat <<EOF

Ready. Next:
  SQL walkthrough : python3 demo-scripts/render_queries.py | mysql -h127.0.0.1 -P$MYSQL_PORT -uroot -t
  Hybrid search   : python3 demo-scripts/render_queries.py sql/03_hybrid_search.sql | mysql -h127.0.0.1 -P$MYSQL_PORT -uroot -t
  Web UI          : docker compose up -d demo-app  ->  http://localhost:${APP_PORT:-8080}
EOF
