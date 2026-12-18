"""Récupération de l'export ICS depuis ADE."""

import re
import tomllib
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen

# À côté de ce fichier, pas dans le dossier courant : systemd et pytest
# ne lancent pas le code depuis src/.
CONFIG_PATH = Path(__file__).with_name("config.toml")


# Un nom de groupe sert aussi de nom de dossier (data/groups/<groupe>/) : rien d'autre.
GROUP_NAME_RE = re.compile(r"[A-Za-z0-9_-]{1,32}")


def load_config(path: Path = CONFIG_PATH) -> dict:
    with open(path, "rb") as f:
        return tomllib.load(f)


def configured_groups(config: dict) -> dict[str, int]:
    """Section [groups] : nom du groupe -> identifiant de ressource ADE.

    Seuls ces groupes sont collectés et servis : un nom tapé par un visiteur
    n'atteint jamais ADE.
    """
    groups = config.get("groups") or {}
    if not groups:
        raise SystemExit("[groups] vide ou absent dans config.toml : voir src/config.example.toml")
    for name, resource in groups.items():
        if not GROUP_NAME_RE.fullmatch(name) or not isinstance(resource, int):
            raise SystemExit(f"[groups] {name} = {resource!r} : nom en lettres, chiffres, - ou _, "
                             f"identifiant ADE entier")
    return dict(sorted(groups.items()))


# The academic year starts in September; August 1st leaves a margin and needs no yearly setting.
ACADEMIC_YEAR_START_MONTH = 8


def window(days_ahead: int, today: date | None = None):
    """Fetch window: from the start of the academic year to today + days_ahead.

    The latest snapshot then holds every past course of the year, which is what the
    site serves for past weeks. Past days never leave the window, so yesterday's
    courses are not mistaken for removed ones.
    """
    today = today or date.today()
    year = today.year if today.month >= ACADEMIC_YEAR_START_MONTH else today.year - 1
    return date(year, ACADEMIC_YEAR_START_MONTH, 1), today + timedelta(days=days_ahead)


def build_url(config: dict, resource: int, start: date, end: date) -> str:
    ade = config["ade"]
    params = {
        "resources": resource,
        "projectId": ade["project_id"],
        "calType": "ical",
        "firstDate": start.isoformat(),
        "lastDate": end.isoformat(),
    }
    return f"{ade['base_url']}?{urlencode(params)}"


def fetch_ics(url: str, timeout: int = 15) -> bytes:
    with urlopen(url, timeout=timeout) as response:
        data = response.read()
    if not data.lstrip().startswith(b"BEGIN:VCALENDAR"):
        raise ValueError(f"Réponse ADE invalide ({len(data)} octets) : pas un calendrier")
    return data