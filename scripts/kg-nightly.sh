#!/bin/bash
# kg-nightly.sh — refresh the Fuseki KG store on ms01 after the nightly curation.
# Export (GB10 Postgres → ttl) → stage on ms01 → atomic mv into data/ → kg-reload.sh.
# Cron 05:00 UTC on GB10 (after the 04:30 curation cron); flock-guarded, 40min cap.
set -euo pipefail
cd "$(dirname "$0")/.."
MS01=alarawms@100.123.139.125
OUT=build/rdf-nightly
rm -rf "$OUT"
mkdir -p "$OUT"
.venv/bin/fhrs-rdf --out "$OUT"
ssh -o BatchMode=yes -o ConnectTimeout=10 "$MS01" 'mkdir -p ~/docker/fuseki/data-staging'
scp -q "$OUT"/*.ttl "$MS01":'~/docker/fuseki/data-staging/'
ssh -o BatchMode=yes "$MS01" 'cd ~/docker/fuseki && mv -f data-staging/*.ttl data/ && bash kg-reload.sh'
echo "[kg-nightly] done $(date -u +%FT%TZ)"