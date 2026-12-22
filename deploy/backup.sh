#!/bin/bash
# Sauvegarde PostgreSQL de HitProSpot -> /var/backups/hitprospot (14 jours)
set -euo pipefail
DIR=/var/backups/hitprospot
mkdir -p "$DIR"
cd "${HPS_DIR:-/opt/hitprospot}"
docker compose exec -T db pg_dump -U hitprospot -Fc hitprospot > "$DIR/hitprospot-$(date +%F-%H%M).dump"
find "$DIR" -name '*.dump' -mtime +14 -delete
chown -R 1000:1000 "$DIR" 2>/dev/null || true  # les conteneurs écrivent aussi les archives .hpsb ici
