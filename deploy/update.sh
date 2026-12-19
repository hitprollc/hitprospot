#!/bin/bash
# Mise à jour : sauvegarde, reconstruction, migrations automatiques au démarrage.
set -euo pipefail
cd "$(dirname "$0")/.."
HPS_DIR=$(pwd) /usr/local/bin/hps-backup || true
git pull --ff-only 2>/dev/null || echo "(pas de dépôt git : mettez à jour les fichiers manuellement)"
docker compose up -d --build
docker image prune -f >/dev/null
