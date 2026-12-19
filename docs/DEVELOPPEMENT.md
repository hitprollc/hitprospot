# Développement local

## Backend

```bash
sudo apt install postgresql python3-venv   # ou utilisez Docker pour PostgreSQL
createuser -P hitprospot && createdb -O hitprospot hitprospot
cd backend
python3 -m venv ../.venv && . ../.venv/bin/activate
pip install -r requirements-dev.txt
export HPS_DATABASE_URL=postgresql+psycopg://hitprospot:hitprospot@localhost:5432/hitprospot
export HPS_DEMO_MODE=true HPS_ADMIN_EMAIL=admin@demo.ht HPS_ADMIN_PASSWORD=demo12345 HPS_PUBLIC_URL=http://localhost:5173
alembic upgrade head
uvicorn app.main:app --reload            # API : http://localhost:8000/api/docs
python -m app.worker                     # dans un 2e terminal
python -m pytest -q                      # tests (SQLite, aucun service requis)
```

Nouvelle migration après modification de `models.py` :
`alembic revision --autogenerate -m "description"` puis `alembic upgrade head`.

## Frontend

```bash
cd frontend
npm install
npm run dev        # http://localhost:5173 (proxy /api vers :8000)
npm run build      # build de production (servi par l'API dans l'image Docker)
```

Traductions : `frontend/src/lib/i18n.tsx` (tableau `[français, english, kreyòl]` par clé) et
`backend/app/templates/portal/_i18n.html` pour le portail captif.
