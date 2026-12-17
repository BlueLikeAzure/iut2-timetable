"""Serveur web : connexion par code d'accès, pages et API JSON, pour chaque groupe de [groups].

Ne lit que les fichiers de data/ (snapshots, journal des changements, dernière
collecte) et n'appelle jamais ADE : c'est le rôle de collect.py et du timer.

En local :      uv run python src/web.py, puis http://localhost:8000 dans
                Chrome ou Firefox (ils acceptent le cookie « Secure » sur localhost)
En production : uvicorn --factory web:create_app, derrière Caddy en HTTPS
                (deploy/timetable-web.service, voir DEPLOY.md)
"""

import html
import json
from datetime import date, datetime, timedelta, timezone
from urllib.parse import parse_qs

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

import api
from auth import ACCESS_FILE, AccessCodes, LoginLimiter, new_session, normalize_code, session_code
from fetch import configured_groups, load_config
from storage import (CHANGES_FILE, LAST_RUN_FILE, ROOT, SNAPSHOTS_DIR, group_dir, load_changes, load_snapshot,
                     resolve_data_dir, snapshot_paths)

WEB_DIR = ROOT / "web"
COOKIE_NAME = "session"
MAX_RANGE_DAYS = 62
# Réglages facultatifs de [web] (voir config.example.toml).
WEB_DEFAULTS = {"session_days": 180, "stale_after_hours": 50, "recent_changes_days": 7}

# Envoyés avec chaque réponse.
SECURITY_HEADERS = {
    # Le navigateur n'exécute que les scripts et styles servis par le site lui-même :
    # même si du texte venu d'ADE contenait du HTML, il ne pourrait rien lancer.
    "Content-Security-Policy": (
        "default-src 'self'; img-src 'self' data:; base-uri 'none'; "
        "form-action 'self'; frame-ancestors 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    # Une fois venu en HTTPS, le navigateur refusera le HTTP simple pendant un an.
    "Strict-Transport-Security": "max-age=31536000",
    # Site sur invitation : rien à faire dans les moteurs de recherche.
    "X-Robots-Tag": "noindex, nofollow",
}


class DataFiles:
    """Lecture des fichiers de data/. Le dernier snapshot reste en mémoire
    tant qu'aucun nouveau fichier n'apparaît."""

    def __init__(self, folder):
        self.folder = folder
        self._path = self._snapshot = None

    def snapshot(self):
        paths = snapshot_paths(self.folder / SNAPSHOTS_DIR)
        if not paths:
            return None
        if paths[-1] != self._path:
            self._snapshot, self._path = load_snapshot(paths[-1]), paths[-1]
        return self._snapshot

    def changes(self):
        return load_changes(self.folder / CHANGES_FILE)

    def last_run(self):
        path = self.folder / LAST_RUN_FILE
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def web_config(config):
    """La section [web], complétée par les valeurs par défaut.

    Le secret est vérifié dès le démarrage : un oubli arrête le serveur tout de
    suite au lieu de le faire planter au premier appel.
    """
    web = config.get("web", {})
    if not web.get("session_secret"):
        raise SystemExit("[web] session_secret manquant dans config.toml : lancer uv run python src/auth.py secret")
    return WEB_DEFAULTS | web


def create_app(config=None, data_folder=None, clock=None):
    config = config or load_config()
    web = web_config(config)
    data_folder = data_folder or resolve_data_dir(config)
    groups = list(configured_groups(config))
    files = {g: DataFiles(group_dir(data_folder, g)) for g in groups}
    access = AccessCodes(data_folder / ACCESS_FILE)
    clock = clock or (lambda: datetime.now(timezone.utc))
    limiter = LoginLimiter()
    login_template = (WEB_DIR / "login.html").read_text(encoding="utf-8")

    # Pas de documentation automatique publique (/docs) : docs/API.md la remplace.
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def add_headers(request, call_next):
        response = await call_next(request)
        response.headers.update(SECURITY_HEADERS)
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"  # données personnelles : aucun cache
        elif request.url.path.startswith("/static/"):
            # Sans en-tête, Safari garde CSS et JS aussi longtemps qu'il veut : après une mise
            # à jour, la web app mélangeait la nouvelle page et d'anciens scripts. « no-cache »
            # garde la copie mais la fait revérifier (304 si rien n'a changé).
            response.headers["Cache-Control"] = "no-cache"
        return response

    def logged_in(request):
        code_id = session_code(web["session_secret"], request.cookies.get(COOKIE_NAME), clock().timestamp())
        # Un code révoqué déconnecte aussitôt, même avec un cookie encore valable.
        return code_id is not None and access.is_active(code_id)

    def require_login(request: Request):
        if not logged_in(request):
            raise HTTPException(401, "Connexion requise")

    def group_files(group: str = Query()):
        """Les fichiers du groupe demandé ; seuls les groupes de [groups] existent."""
        if group not in files:
            raise HTTPException(404, "Groupe inconnu")
        return files[group]

    def latest_snapshot(data):
        snapshot = data.snapshot()
        if snapshot is None:
            raise HTTPException(503, "Aucun snapshot pour ce groupe : lancer src/collect.py")
        return snapshot

    def recent(data, now):
        return api.recent_kinds(data.changes(), now, web["recent_changes_days"])

    # --- Pages -------------------------------------------------------------

    def login_page(message="", status=200, code=""):
        page = (login_template.replace("<!--MESSAGE-->", html.escape(message))
                .replace("<!--CODE-->", html.escape(code, quote=True)))
        return HTMLResponse(page, status_code=status, headers={"Cache-Control": "no-store"})

    @app.get("/")
    def index(request: Request):
        if not logged_in(request):
            return RedirectResponse("/login", status_code=303)
        return FileResponse(WEB_DIR / "index.html", headers={"Cache-Control": "no-cache"})

    @app.get("/login")
    def login_form(request: Request, code: str = ""):
        # Lien d'invitation : /login?code=... pré-remplit le champ, il reste à appuyer sur le bouton.
        # Une simple visite (GET) ne connecte jamais : un aperçu de lien ne consomme rien.
        if logged_in(request):
            return RedirectResponse("/", status_code=303)
        return login_page(code=normalize_code(code)[:64])

    @app.post("/login")
    async def login(request: Request):
        # Derrière Caddy, uvicorn --proxy-headers met ici la vraie adresse du client.
        ip = request.client.host if request.client else "?"
        now = clock().timestamp()
        if limiter.blocked(ip, now):
            return login_page("Trop de tentatives. Réessaie dans 15 minutes.", 429)
        form = parse_qs((await request.body()).decode())
        code_id = access.check(form.get("code", [""])[0])
        if code_id is None:
            limiter.record_failure(ip, now)
            return login_page("Code incorrect ou révoqué.", 401)
        limiter.forget(ip)
        response = RedirectResponse("/", status_code=303)
        response.set_cookie(
            COOKIE_NAME, new_session(web["session_secret"], code_id, web["session_days"], now),
            max_age=web["session_days"] * 86400,
            httponly=True,   # illisible par JavaScript
            secure=True,     # jamais envoyé en HTTP simple
            samesite="lax",  # pas envoyé par les requêtes POST venues d'autres sites
        )
        return response

    @app.post("/logout")
    def logout():
        response = RedirectResponse("/login", status_code=303)
        response.delete_cookie(COOKIE_NAME, httponly=True, secure=True, samesite="lax")
        return response

    # --- API JSON : chaque route exige d'être connecté ----------------------

    router = APIRouter(prefix="/api", dependencies=[Depends(require_login)])

    @router.get("/groups")
    def group_list():
        return {"groups": groups}

    @router.get("/status")
    def status(data: DataFiles = Depends(group_files)):
        return api.status_json(data.snapshot(), data.last_run(), clock(), web["stale_after_hours"])

    @router.get("/courses")
    def courses(first: date = Query(alias="from"), last: date = Query(alias="to"),
                data: DataFiles = Depends(group_files)):
        if last < first or last - first > timedelta(days=MAX_RANGE_DAYS):
            raise HTTPException(400, f"Il faut from <= to, sur {MAX_RANGE_DAYS} jours au plus")
        snapshot = latest_snapshot(data)
        return {
            "from": first.isoformat(),
            "to": last.isoformat(),
            "fetched_at": api.iso(snapshot.fetched_at),
            "window": api.window_json(snapshot),
            "courses": api.courses_between(snapshot, first, last, recent(data, clock())),
        }

    @router.get("/next")
    def next_course(data: DataFiles = Depends(group_files)):
        snapshot, now = latest_snapshot(data), clock()
        kinds = recent(data, now)
        current, following = api.current_and_next(snapshot, now)
        return {
            "now": api.iso(now),
            "fetched_at": api.iso(snapshot.fetched_at),
            "current": api.course_json(current, kinds.get(current.uid, ())) if current else None,
            "next": api.course_json(following, kinds.get(following.uid, ())) if following else None,
        }

    @router.get("/changes")
    def changes(days: int = Query(14, ge=1, le=90), data: DataFiles = Depends(group_files)):
        return {"days": days, "changes": api.change_items(data.changes(), clock(), days)}

    app.include_router(router)
    app.mount("/static", StaticFiles(directory=WEB_DIR / "static"), name="static")
    return app


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(create_app(), host="127.0.0.1", port=8000)
