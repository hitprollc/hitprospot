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

# Depuis la v1.1 l'administration exige HTTPS. Une installation sans domaine reste accessible
# (en HTTP, avec avertissement) au lieu d'être bloquée après la mise à jour.
if grep -q '^HPS_DOMAIN=:80' .env && ! grep -q '^HPS_ALLOW_INSECURE_HTTP=' .env; then
  echo "HPS_ALLOW_INSECURE_HTTP=true" >> .env
  echo "    ATTENTION : installation sans domaine, tableau de bord en HTTP clair. Configurez un domaine (docs/INSTALLATION.md)."
fi

# Module 8 : dossier des sauvegardes chiffrées, monté dans les conteneurs (utilisateur 1000)
mkdir -p /var/backups/hitprospot && chown 1000:1000 /var/backups/hitprospot && chmod 700 /var/backups/hitprospot

echo "==> Reconstruction et redémarrage"
docker compose up -d --build
docker image prune -f >/dev/null
docker compose ps
