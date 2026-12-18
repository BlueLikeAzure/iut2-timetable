"""Snapshots JSON datés : un fichier par récupération réussie.

Format d'un snapshot (dates en UTC, fenêtre en jours calendaires) :

    {
      "fetched_at": "2026-11-18T16:47:03+00:00",
      "window_start": "2026-11-16",
      "window_end": "2027-03-18",
      "courses": [ <course_to_dict(c)>, ... ]
    }
"""

import dataclasses
import json
import os
import tempfile
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from parser import Course

# Dossier de données ([storage] data_dir dans config.toml) :
#   access.json, collect.log          communs
#   groups/<groupe>/snapshots/        un dossier par groupe de [groups]
#   groups/<groupe>/changes.json
#   groups/<groupe>/last_run.json
ROOT = Path(__file__).resolve().parent.parent
GROUPS_DIR = "groups"
SNAPSHOTS_DIR = "snapshots"
CHANGES_FILE = "changes.json"
LAST_RUN_FILE = "last_run.json"

# Nom de fichier en UTC : l'ordre alphabétique est alors l'ordre chronologique,
# même la nuit du passage à l'heure d'hiver (où 02:30 heure de Paris existe deux fois).
FILENAME_FORMAT = "%Y-%m-%d_%H%M"
FILENAME_GLOB = "????-??-??_????.json"


@dataclass
class Snapshot:
    path: Path
    fetched_at: datetime
    window_start: date
    window_end: date
    courses: list[Course]


def resolve_data_dir(config):
    """Dossier des données, relatif à la racine du projet."""
    return ROOT / config["storage"]["data_dir"]


def group_dir(data_dir, group):
    """Dossier d'un groupe : ses snapshots, son journal de changements, sa dernière collecte."""
    return Path(data_dir) / GROUPS_DIR / group


def course_to_dict(course):
    d = dataclasses.asdict(course)
    d["date_start"] = d["date_start"].isoformat()
    d["date_end"] = d["date_end"].isoformat()
    return d


def dict_to_course(d):
    d = dict(d)
    d["date_start"] = datetime.fromisoformat(d["date_start"])
    d["date_end"] = datetime.fromisoformat(d["date_end"])
    return Course(**d)


def write_json_atomic(path, data):
    """Écrit dans un fichier temporaire du même dossier, puis le renomme.

    os.replace est atomique : un lecteur (le site) voit soit l'ancien fichier
    complet, soit le nouveau complet, jamais un fichier à moitié écrit.
    Le temporaire doit être dans le même dossier : un renommage n'est
    atomique qu'à l'intérieur d'un même système de fichiers.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())  # données sur le disque avant le renommage
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def save_snapshot(courses, start, end, folder="snapshots", fetched_at=None):
    fetched_at = (fetched_at or datetime.now(timezone.utc)).astimezone(timezone.utc)
    data = {
        "fetched_at": fetched_at.isoformat(),
        "window_start": start.isoformat(),
        "window_end": end.isoformat(),
        # trié pour que deux snapshots identiques donnent deux fichiers identiques
        "courses": [course_to_dict(c) for c in sorted(courses, key=lambda c: (c.date_start, c.uid))],
    }
    path = Path(folder) / f"{fetched_at:{FILENAME_FORMAT}}.json"
    write_json_atomic(path, data)
    return path


def load_snapshot(path):
    path = Path(path)
    data = json.loads(path.read_text(encoding="utf-8"))
    return Snapshot(
        path=path,
        fetched_at=datetime.fromisoformat(data["fetched_at"]),
        window_start=date.fromisoformat(data["window_start"]),
        window_end=date.fromisoformat(data["window_end"]),
        courses=[dict_to_course(d) for d in data["courses"]],
    )


def snapshot_paths(folder="snapshots"):
    """Snapshots du plus ancien au plus récent (le nom suffit à les trier).

    Le motif exclut les temporaires « .tmp-*.json » d'une écriture en cours.
    """
    return sorted(Path(folder).glob(FILENAME_GLOB))


def snapshot_time(path):
    """When a snapshot was taken, from its file name (UTC)."""
    return datetime.strptime(Path(path).stem, FILENAME_FORMAT).replace(tzinfo=timezone.utc)


# The latest snapshot is the one served; the one before it is kept as a fallback.
KEEP_LATEST = 2


def prune_snapshots(folder, keep_days, now):
    """Delete snapshots older than keep_days and return how many were deleted.

    The latest snapshot already holds the whole academic year: older ones are only a
    safety net, in case ADE ever loses past courses.
    """
    cutoff = now - timedelta(days=keep_days)
    old = [path for path in snapshot_paths(folder)[:-KEEP_LATEST] if snapshot_time(path) < cutoff]
    for path in old:
        path.unlink()
    return len(old)


def load_latest_snapshot(folder="snapshots"):
    paths = snapshot_paths(folder)
    return load_snapshot(paths[-1]) if paths else None


def load_previous_snapshot(folder="snapshots"):
    """L'avant-dernier snapshot : le point de comparaison du dernier."""
    paths = snapshot_paths(folder)
    return load_snapshot(paths[-2]) if len(paths) >= 2 else None


def load_changes(path):
    """Journal des changements, du plus ancien au plus récent ([] s'il n'existe pas encore)."""
    path = Path(path)
    if not path.exists():
        return []
    return json.loads(path.read_text(encoding="utf-8"))["entries"]


def append_change(path, entry):
    # Réécriture complète, atomique : le site peut lire le fichier à tout moment.
    write_json_atomic(path, {"entries": load_changes(path) + [entry]})
