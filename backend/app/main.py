import logging
import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .api import auth, dashboard, integrations, payments, plans, public, resellers, routers, sales, sessions, settings, sites, users, vouchers
from .config import get_settings
from .db import SessionLocal
from .seed import ensure_admin, seed_demo

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
s = get_settings()
app = FastAPI(title="HitProSpot API", version="1.0.0", docs_url="/api/docs", openapi_url="/api/openapi.json")

if s.cors_list:
    app.add_middleware(CORSMiddleware, allow_origins=s.cors_list, allow_credentials=True, allow_methods=["*"], allow_headers=["*"])

for m in (auth, users, sites, routers, plans, vouchers, sessions, sales, resellers, payments, dashboard, settings, integrations, public):
    app.include_router(m.router)


@app.get("/api/health")
def health():
    return {"status": "ok", "demo_mode": s.demo_mode}


@app.on_event("startup")
def bootstrap():
    db = SessionLocal()
    try:
        ensure_admin(db)
        if s.demo_mode:
            seed_demo(db)
    finally:
        db.close()


# Tableau de bord (build React) servi par l'API : une seule application à héberger.
STATIC = os.environ.get("HPS_STATIC_DIR", os.path.join(os.path.dirname(__file__), "..", "static"))
if os.path.isdir(STATIC):
    app.mount("/assets", StaticFiles(directory=os.path.join(STATIC, "assets")), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        f = os.path.join(STATIC, path)
        if path and os.path.isfile(f) and os.path.realpath(f).startswith(os.path.realpath(STATIC)):
            return FileResponse(f)
        return FileResponse(os.path.join(STATIC, "index.html"))
