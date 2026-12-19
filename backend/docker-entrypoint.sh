#!/bin/sh
set -e
if [ "${HPS_RUN_MIGRATIONS:-1}" = "1" ]; then
  echo "HitProSpot: migrations de la base..."
  for i in 1 2 3 4 5 6 7 8 9 10; do alembic upgrade head && break; echo "base indisponible, nouvel essai ($i)"; sleep 3; done
fi
exec "$@"
