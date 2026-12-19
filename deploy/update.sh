#!/bin/bash
# Mise à jour depuis GitHub : sauvegarde, git pull (branche main), reconstruction.
# Les migrations de la base sont appliquées automatiquement au démarrage de l'API.
set -euo pipefail
cd "$(dirname "$0")/.."
OWNER=$(stat -c %U .)   # propriétaire du dossier = utilisateur qui possède la clé GitHub

echo "==> Sauvegarde de la base"
HPS_DIR=$(pwd) /usr/local/bin/hps-backup || echo "(sauvegarde ignorée : base pas encore démarrée ?)"

echo "==> Récupération de la dernière version (main)"
if [ "$OWNER" != root ] && [ "$(id -u)" = 0 ]; then
  sudo -u "$OWNER" git pull --ff-only origin main
else
  git pull --ff-only origin main
fi
git log -1 --format='    version : %h  %s (%cd)' --date=short

echo "==> Reconstruction et redémarrage"
docker compose up -d --build
docker image prune -f >/dev/null
docker compose ps
