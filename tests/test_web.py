"""Site et API, sur les vraies données du 18/11 : connexion par code, cookie, groupes, routes JSON."""

import re
from datetime import date, datetime, timezone

import pytest
from fastapi.testclient import TestClient

from auth import add_code, code_hash, revoke_code, save_access
from diff import compare, to_entry
from storage import LAST_RUN_FILE, Snapshot, append_change, group_dir, save_snapshot, write_json_atomic
from web import create_app

CODE = "TEST-CODE-2345"
CONFIG = {
    "storage": {"data_dir": "inutilisé, les tests passent leur propre dossier"},
    # INFO1D1 est configuré mais n'a encore aucune collecte.
    "groups": {"INFO1D2": 40442, "INFO1D1": 40441},
    "web": {
        "session_secret": "secret-de-test",
        "session_days": 180,
        "stale_after_hours": 50,
        "recent_changes_days": 7,
    },
}
# Avec des microsecondes, comme les instants mesurés par le serveur en vrai.
FETCHED = datetime(2026, 11, 18, 16, 44, 3, 512345, tzinfo=timezone.utc)
THURSDAY_0830 = datetime(2026, 11, 19, 7, 30, 12, 345678, tzinfo=timezone.utc)  # jeudi 19/11, 8h30 à Paris
G = "group=INFO1D2"
API_ROUTES = [f"/api/status?{G}", f"/api/next?{G}", f"/api/changes?{G}",
              f"/api/courses?from=2026-11-19&to=2026-11-19&{G}", "/api/groups"]


def write_access(folder):
    """Un code d'accès actif, CODE, dans le dossier de données."""
    save_access(folder / "access.json", [{"id": "test01", "name": "Test", "hash": code_hash(CODE),
                                          "created_at": "2026-11-18T00:00:00+00:00", "revoked_at": None}])


@pytest.fixture(scope="module")
def data_folder(tmp_path_factory, courses_0918, courses_1118):
    """Ce que la collecte du 18/11 aurait laissé pour INFO1D2 : un snapshot et le changement depuis le 18/09."""
    folder = tmp_path_factory.mktemp("data")
    write_access(folder)
    group = group_dir(folder, "INFO1D2")
    path = save_snapshot(courses_1118, date(2026, 11, 16), date(2027, 3, 18), group / "snapshots", fetched_at=FETCHED)
    old = Snapshot(group / "2026-09-18_1418.json", datetime(2026, 9, 18, 14, 18, tzinfo=timezone.utc),
                   date(2026, 9, 14), date(2026, 12, 18), courses_0918)
    new = Snapshot(path, FETCHED, date(2026, 11, 16), date(2027, 3, 18), courses_1118)
    append_change(group / "changes.json", to_entry(compare(old, new, 25), old, new))
    write_json_atomic(group / LAST_RUN_FILE, {"ran_at": FETCHED.isoformat(), "status": "ok", "courses": 252,
                                              "message": "252 cours enregistrés"})
    return folder


def make_client(folder, now=THURSDAY_0830, config=CONFIG):
    # https : sinon le client de test, comme un navigateur, ne renverrait pas le cookie « Secure »
    return TestClient(create_app(config, folder, clock=lambda: now), base_url="https://testserver")


def login(client, code=CODE):
    return client.post("/login", data={"code": code}, follow_redirects=False)


def logged_in_client(folder, now=THURSDAY_0830):
    client = make_client(folder, now)
    assert login(client).status_code == 303
    return client


@pytest.fixture
def client(data_folder):
    return logged_in_client(data_folder)


# --- Connexion ----------------------------------------------------------------

@pytest.mark.parametrize("route", API_ROUTES)
def test_api_requires_login(data_folder, route):
    assert make_client(data_folder).get(route).status_code == 401


def test_home_redirects_to_login(data_folder):
    response = make_client(data_folder).get("/", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/login"


def test_login_page_and_assets_are_public(data_folder):
    client = make_client(data_folder)
    assert 'name="code"' in client.get("/login").text
    assert client.get("/static/style.css").status_code == 200
    assert client.get("/static/manifest.json").status_code == 200


def test_invite_link_prefills_the_code_without_logging_in(data_folder):
    client = make_client(data_folder)
    response = client.get("/login?code=test-code-2345")
    assert 'value="TESTCODE2345"' in response.text
    assert "set-cookie" not in response.headers  # un GET ne connecte jamais
    # rien d'autre que des lettres et des chiffres n'arrive dans la page
    assert '"><script>' not in client.get('/login?code="><script>alert(1)</script>').text


def test_wrong_code(data_folder):
    response = login(make_client(data_folder), "AAAA-BBBB-CCCC")
    assert response.status_code == 401
    assert "Code incorrect ou révoqué." in response.text
    assert "set-cookie" not in response.headers


def test_code_is_accepted_without_dashes(data_folder):
    assert login(make_client(data_folder), "testcode2345").status_code == 303


def test_session_cookie_flags(data_folder):
    response = login(make_client(data_folder))
    assert response.status_code == 303 and response.headers["location"] == "/"
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "secure" in cookie and "samesite=lax" in cookie
    assert "max-age=15552000" in cookie  # 180 jours


def test_logged_in_pages(client):
    assert '<main id="view"' in client.get("/").text
    assert client.get("/login", follow_redirects=False).status_code == 303  # déjà connecté


def test_forged_cookie_is_rejected(data_folder):
    client = make_client(data_folder)
    client.cookies.set("session", "test01.99999999999.signature-inventee")
    assert client.get("/api/groups").status_code == 401


def test_revoking_a_code_logs_its_devices_out(tmp_path):
    code = add_code(tmp_path / "access.json", "Léa")
    client = make_client(tmp_path)
    assert login(client, code).status_code == 303
    assert client.get("/api/groups").status_code == 200

    revoke_code(tmp_path / "access.json", "Léa")
    assert client.get("/api/groups").status_code == 401  # même cookie, code révoqué
    assert login(client, code).status_code == 401


def test_logout(client):
    response = client.post("/logout", follow_redirects=False)
    assert response.headers["location"] == "/login"
    assert client.get("/api/groups").status_code == 401


def test_login_attempts_are_limited(data_folder):
    client = make_client(data_folder)
    for _ in range(5):
        assert login(client, "AAAA-BBBB-CCCC").status_code == 401
    # Bloqué, même avec le bon code
    response = login(client)
    assert response.status_code == 429
    assert "set-cookie" not in response.headers


def test_security_headers(client):
    for response in (client.get("/login"), client.get(f"/api/status?{G}")):
        assert "script-src" not in response.headers["content-security-policy"]  # default-src 'self' suffit
        assert response.headers["content-security-policy"].startswith("default-src 'self'")
        assert response.headers["x-content-type-options"] == "nosniff"
        assert response.headers["x-robots-tag"] == "noindex, nofollow"  # site sur invitation
    assert client.get(f"/api/status?{G}").headers["cache-control"] == "no-store"


def test_static_files_are_revalidated(client):
    # Sinon Safari garde d'anciens scripts après une mise à jour (page nouvelle, JS ancien).
    response = client.get("/static/js/app.js")
    assert response.headers["cache-control"] == "no-cache"
    # La copie reste valable tant que le fichier ne change pas : 304, rien n'est renvoyé.
    again = client.get("/static/js/app.js", headers={"If-None-Match": response.headers["etag"]})
    assert again.status_code == 304


def test_no_public_api_docs(data_folder):
    client = make_client(data_folder)
    assert client.get("/docs").status_code == 404
    assert client.get("/openapi.json").status_code == 404


def test_missing_web_config_stops_the_server(data_folder):
    with pytest.raises(SystemExit, match="auth.py secret"):
        create_app({"web": {}, "groups": CONFIG["groups"]}, data_folder)


def test_missing_groups_stops_the_server(data_folder):
    with pytest.raises(SystemExit, match=r"\[groups\]"):
        create_app({"web": CONFIG["web"]}, data_folder)
    with pytest.raises(SystemExit, match=r"\[groups\]"):
        create_app({"web": CONFIG["web"], "groups": {"../etc": 1}}, data_folder)


def test_optional_web_settings_have_defaults(data_folder):
    # Seul le secret est obligatoire : un réglage oublié ne doit pas faire planter
    # le site au premier appel (arrivé lors du déploiement).
    config = {"web": {"session_secret": CONFIG["web"]["session_secret"]}, "groups": CONFIG["groups"]}
    client = make_client(data_folder, config=config)
    assert "max-age=15552000" in login(client).headers["set-cookie"].lower()  # 180 jours
    assert client.get(f"/api/courses?from=2026-11-19&to=2026-11-19&{G}").status_code == 200
    assert client.get(f"/api/status?{G}").json()["stale_after_hours"] == 50


# --- Groupes --------------------------------------------------------------------

def test_groups(client):
    assert client.get("/api/groups").json() == {"groups": ["INFO1D1", "INFO1D2"]}


@pytest.mark.parametrize("route", ["/api/status", "/api/next", "/api/changes",
                                   "/api/courses?from=2026-11-19&to=2026-11-19"])
def test_group_is_required_and_checked(client, route):
    sep = "&" if "?" in route else "?"
    assert client.get(route).status_code == 422                          # pas de groupe
    assert client.get(f"{route}{sep}group=INFO9Z9").status_code == 404   # pas dans [groups]
    assert client.get(f"{route}{sep}group=../../etc").status_code == 404


def test_group_without_collection_yet(client):
    assert client.get("/api/next?group=INFO1D1").status_code == 503
    status = client.get("/api/status?group=INFO1D1").json()
    assert status["last_success_at"] is None and status["stale"] is True
    assert client.get("/api/changes?group=INFO1D1").json()["changes"] == []


# --- API ------------------------------------------------------------------------

def test_courses_of_a_day(client):
    body = client.get(f"/api/courses?from=2026-11-19&to=2026-11-19&{G}").json()
    assert body["window"] == {"start": "2026-11-16", "end": "2027-03-18"}
    assert [(c["label"], c["rooms"]) for c in body["courses"]] == [
        ("Com", ["104"]),
        ("SQL", ["033"]),
        ("Tutorat Info - Maths (pour les inscrits)", ["104", "035"]),
    ]
    com = body["courses"][0]
    assert com["start"] == "2026-11-19T07:00:00+00:00"  # 08:00 à Paris, en UTC dans l'API
    assert com["code"] == "R1.11" and com["type"] == "TP" and com["building"] == "DG"
    assert com["recent_changes"] == ["room_assigned"]


@pytest.mark.parametrize("query, status", [
    ("from=2026-11-20&to=2026-11-19", 400),   # à l'envers
    ("from=2026-11-01&to=2027-02-01", 400),   # plus de 62 jours
    ("from=hier&to=2026-11-19", 422),         # pas une date
    ("to=2026-11-19", 422),                   # paramètre manquant
])
def test_courses_rejects_bad_ranges(client, query, status):
    assert client.get(f"/api/courses?{query}&{G}").status_code == status


def test_label_falls_back_to_course_name(client):
    # Atelier de la semaine d'accueil : pas de nom court, l'intitulé R1.xx sert de nom.
    body = client.get(f"/api/courses?from=2026-09-09&to=2026-09-09&{G}").json()
    [linux] = [c for c in body["courses"] if c["summary"] == "Atelier Linux"]
    assert linux["short_name"] is None
    assert linux["label"].startswith("R1.04 ")


def test_next_during_a_course(client):
    body = client.get(f"/api/next?{G}").json()
    assert (body["current"]["label"], body["current"]["rooms"]) == ("Com", ["104"])
    assert (body["next"]["label"], body["next"]["rooms"]) == ("SQL", ["033"])


def test_next_between_two_days(data_folder):
    client = make_client(data_folder, now=datetime(2026, 11, 19, 20, 0, tzinfo=timezone.utc))  # 21h
    login(client)
    body = client.get(f"/api/next?{G}").json()
    assert body["current"] is None
    assert body["next"]["start"].startswith("2026-11-20")


def test_changes(client):
    body = client.get(f"/api/changes?{G}").json()
    types = [item["type"] for item in body["changes"]]
    assert (types.count("added"), types.count("removed"), types.count("modified")) == (5, 2, 52)
    assigned = next(i for i in body["changes"] if i["type"] == "modified" and "room_assigned" in i["kinds"])
    assert assigned["before"]["room_pending"] is True and assigned["after"]["room_pending"] is False
    assert "location" not in assigned["before"]  # noms de l'API, pas les noms internes


def test_old_changes_are_not_listed(data_folder):
    client = logged_in_client(data_folder, now=datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc))
    assert client.get(f"/api/changes?days=14&{G}").json()["changes"] == []  # détectés le 18/11, plus de 14 jours


def test_status(client):
    body = client.get(f"/api/status?{G}").json()
    assert body["last_success_at"] == "2026-11-18T16:44:03+00:00"
    assert body["courses"] == 252
    assert body["stale"] is False
    assert body["last_run"]["status"] == "ok"


def test_status_becomes_stale(data_folder):
    client = make_client(data_folder, now=datetime(2026, 11, 21, 0, 0, tzinfo=timezone.utc))  # 55 h plus tard
    login(client)
    assert client.get(f"/api/status?{G}").json()["stale"] is True


def test_no_snapshot_yet(tmp_path):
    write_access(tmp_path)
    client = logged_in_client(tmp_path)
    assert client.get(f"/api/next?{G}").status_code == 503
    status = client.get(f"/api/status?{G}").json()
    assert status["last_success_at"] is None and status["stale"] is True


def datetimes(value):
    """Toutes les dates-heures d'une réponse JSON, à n'importe quelle profondeur."""
    if isinstance(value, dict):
        value = list(value.values())
    if isinstance(value, list):
        return [found for item in value for found in datetimes(item)]
    return [value] if isinstance(value, str) and re.match(r"\d{4}-\d{2}-\d{2}T", value) else []


def test_datetimes_are_whole_seconds(client):
    # Une seule forme à décoder pour les clients : le décodeur de dates de Swift
    # refuse par défaut les microsecondes que le serveur mesure.
    found = [d for route in API_ROUTES for d in datetimes(client.get(route).json())]
    assert {"2026-11-18T16:44:03+00:00", "2026-11-19T07:30:12+00:00"} <= set(found)
    assert [d for d in found if not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+00:00", d)] == []
