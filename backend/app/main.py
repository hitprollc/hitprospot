import logging
import mimetypes
import os

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from .api import auth, client_app, roaming, backups, bandwidth, dashboard, integrations, payments, notifications, plans, promos, public, reports, renewals, reseller_portal, resellers, tickets, wan, routers, sales, security, sessions, settings, sites, users, vouchers
from .config import get_settings
from .db import SessionLocal
from .seed import ensure_admin, seed_demo

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
s = get_settings()
if s.is_production and s.weak_secret():
    # HPS_SECRET_KEY protège les sessions ET chiffre les mots de passe MikroTik / clés WireGuard.
    raise RuntimeError("HPS_SECRET_KEY absent ou trop faible : générez-le avec `openssl rand -hex 32`")
_docs = not s.is_production or s.demo_mode
app = FastAPI(title="HitProSpot API", version="1.1.0", docs_url="/api/docs" if _docs else None,
              openapi_url="/api/openapi.json" if _docs else None, redoc_url=None)


@app.middleware("http")
async def security_layer(request: Request, call_next):
    path = request.url.path
    # Production : aucune action d'administration en HTTP clair (identifiants, jetons, secrets).
    if (s.is_production and not s.allow_insecure_http and request.url.scheme != "https"
            and path.startswith("/api/") and not path.startswith(("/api/public/", "/api/health"))):
        return JSONResponse({"detail": "HTTPS obligatoire pour l'administration (configurez HPS_DOMAIN)"}, status_code=403)
    response = await call_next(request)
    h = response.headers
    h.setdefault("X-Content-Type-Options", "nosniff")
    h.setdefault("X-Frame-Options", "SAMEORIGIN")
    h.setdefault("Referrer-Policy", "no-referrer" if path.startswith(("/buy", "/api/public")) else "strict-origin-when-cross-origin")
    if path.startswith("/api/") or path.startswith("/buy"):
        h.setdefault("Cache-Control", "no-store")
    if request.url.scheme == "https":
        h.setdefault("Strict-Transport-Security", "max-age=31536000")
    return response

if s.cors_list:
    app.add_middleware(CORSMiddleware, allow_origins=s.cors_list, allow_credentials=True, allow_methods=["*"], allow_headers=["*"])

for m in (auth, users, sites, routers, plans, vouchers, sessions, sales, resellers, payments, dashboard, settings, integrations,
          security, reseller_portal, renewals, tickets, notifications, wan, bandwidth, backups, promos, reports, client_app, roaming, public):
    app.include_router(m.router)


@app.get("/api/health")
def health():
    return {"status": "ok", "demo_mode": s.demo_mode}


@app.get("/.well-known/assetlinks.json", include_in_schema=False)
def assetlinks():
    """Lien entre l'application Play Store (TWA) et ce site : sans lui, Android affiche une barre d'adresse."""
    from .services.client_app import asset_links
    from .services.settings_store import get_setting

    db = SessionLocal()
    try:
        return JSONResponse(asset_links(get_setting(db, "client_app")))
    finally:
        db.close()


@app.get("/privacy", include_in_schema=False)
def privacy_page():
    return RedirectResponse("/api/public/app/privacy")


@app.get("/api/health/full")
def health_full():
    """Pour un moniteur extérieur : 503 si la base ou le worker ne fonctionnent plus."""
    from .services.heartbeat import status

    db = SessionLocal()
    try:
        code, body = status(db)
    finally:
        db.close()
    return JSONResponse(body, status_code=code)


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

    mimetypes.add_type("application/manifest+json", ".webmanifest")
    NO_CACHE = {"Cache-Control": "no-cache"}  # toujours revalidés : mises à jour visibles tout de suite

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        f = os.path.join(STATIC, path)
        if path and os.path.isfile(f) and os.path.realpath(f).startswith(os.path.realpath(STATIC)):
            name = os.path.basename(path)
            return FileResponse(f, headers=NO_CACHE if name in ("sw.js", "manifest.webmanifest", "index.html") else None)
        if path == "app" or path.startswith("app/"):  # application client (PWA séparée, portée /app/)
            return FileResponse(os.path.join(STATIC, "app", "index.html"), headers=NO_CACHE)
        return FileResponse(os.path.join(STATIC, "index.html"), headers=NO_CACHE)
