"""Collecte planifiée : ADE -> vérifications -> snapshot, pour chaque groupe de [groups].

Lancé par le timer systemd (deploy/), jamais par le site.
Principe : en cas de doute, ne rien écrire. Le dernier bon snapshot reste
la référence et le site continue de l'afficher.

Les groupes sont collectés l'un après l'autre, avec une pause entre deux
requêtes pour ménager ADE. L'échec d'un groupe n'empêche pas les suivants.

Usage : python src/collect.py [--group GROUPE] [--force]

Codes de sortie : 0 tous les snapshots enregistrés, 1 au moins un échec (réseau,
réponse invalide, parsing), 2 au moins un export suspect non enregistré (et aucun
échec). Un code non nul marque l'unité systemd en échec, ce qui se voit avec
`systemctl --failed`.
"""

import argparse
import logging
import sys
import time
from datetime import datetime, timezone

from diff import compare, paris_day, to_entry
from fetch import build_url, configured_groups, fetch_ics, load_config, window
from parser import PARIS, parse_ics
from storage import (CHANGES_FILE, LAST_RUN_FILE, SNAPSHOTS_DIR, Snapshot, append_change, group_dir,
                     load_latest_snapshot, prune_snapshots, resolve_data_dir, save_snapshot,
                     write_json_atomic)

OK, FAILED, SUSPICIOUS = 0, 1, 2
STATUS_NAMES = {OK: "ok", FAILED: "error", SUSPICIOUS: "suspicious"}
DEFAULT_PAUSE = 3  # secondes entre deux requêtes à ADE ([fetch] pause)
DEFAULT_KEEP_DAYS = 30  # [storage] keep_days: how long older snapshots are kept

# Aucun nom d'enseignant ne doit apparaître dans les logs :
# on n'y écrit que des nombres, des dates et des noms de fichiers.
log = logging.getLogger("collect")

# Fonctions appelées avec chaque Diff non vide, une fois enregistré.
# Vide pour l'instant : un notifieur (Discord, push) viendra s'ajouter ici,
# par exemple NOTIFIERS = [notify_discord], avec describe(diff) pour le texte.
NOTIFIERS = []


def count_between(courses, first, last):
    """Nombre de cours dont le jour (à Paris) est dans [first, last]."""
    return sum(first <= paris_day(c) <= last for c in courses)


def suspicious_reason(courses, first_day, end, previous, min_ratio):
    """Explication si l'export semble anormal, sinon None.

    Only days from first_day (today) on are compared, within the period both windows
    cover: ADE may clean up past courses without the export being wrong.
    """
    if not courses:
        return "aucun cours dans la réponse"
    if previous is None:
        return None
    first = max(first_day, previous.window_start)
    last = min(end, previous.window_end)
    before = count_between(previous.courses, first, last)
    after = count_between(courses, first, last)
    if after < before * min_ratio:
        return f"{after} cours du {first} au {last}, contre {before} dans le snapshot précédent"
    return None


def finish(data_dir, ran_at, status, message, courses=None):
    """Journalise le résultat et l'écrit dans last_run.json (lu par /api/status)."""
    level = {OK: logging.INFO, SUSPICIOUS: logging.WARNING, FAILED: logging.ERROR}[status]
    log.log(level, "%s : %s", data_dir.name, message)  # le dossier porte le nom du groupe
    write_json_atomic(data_dir / LAST_RUN_FILE, {
        "ran_at": ran_at.isoformat(),
        "status": STATUS_NAMES[status],
        "courses": courses,
        "message": message,
    })
    return status


def record_changes(previous, current, data_dir, mass_threshold):
    """Compare au snapshot précédent et ajoute le résultat au journal des changements."""
    diff = compare(previous, current, mass_threshold)
    if not diff.is_empty():
        append_change(data_dir / CHANGES_FILE, to_entry(diff, previous, current))
        for notify in NOTIFIERS:
            notify(diff)
    return diff


def collect(config, group, data_dir, *, fetch=fetch_ics, force=False, now=None):
    """Une collecte pour un groupe ; data_dir est le dossier de ce groupe."""
    now = now or datetime.now(timezone.utc)
    snapshots_dir = data_dir / SNAPSHOTS_DIR
    today = now.astimezone(PARIS).date()
    start, end = window(config["fetch"]["days_ahead"], today=today)

    try:
        data = fetch(build_url(config, config["groups"][group], start, end), config["fetch"]["timeout"])
    except Exception as e:  # réseau, HTTP, délai dépassé, réponse qui n'est pas un ICS
        return finish(data_dir, now, FAILED, f"récupération impossible : {e}")

    try:
        courses = parse_ics(data)
    except Exception as e:
        # Seulement le type : le message peut citer une ligne de l'ICS, donc un nom de prof.
        return finish(data_dir, now, FAILED, f"parsing impossible ({type(e).__name__})")

    previous = load_latest_snapshot(snapshots_dir)
    reason = suspicious_reason(courses, today, end, previous, config["guard"]["min_ratio"])
    if reason and not force:
        return finish(data_dir, now, SUSPICIOUS, f"export suspect, non enregistré : {reason}", len(courses))

    path = save_snapshot(courses, start, end, snapshots_dir, fetched_at=now)
    message = f"{len(courses)} cours enregistrés dans {path.name}"
    if reason:
        message += f" (forcé malgré : {reason})"

    if previous is not None:
        current = Snapshot(path, now, start, end, courses)
        try:
            diff = record_changes(previous, current, data_dir, config["diff"]["mass_threshold"])
        except Exception as e:
            # Le snapshot reste enregistré : la prochaine collecte comparera à celui-ci.
            return finish(data_dir, now, FAILED, f"{message}, mais comparaison impossible ({type(e).__name__})",
                          len(courses))
        message += f" ; changements : {diff.summary()}"
    keep_days = config.get("storage", {}).get("keep_days", DEFAULT_KEEP_DAYS)
    if pruned := prune_snapshots(snapshots_dir, keep_days, now):
        message += f" ; {pruned} ancien(s) snapshot(s) supprimé(s)"
    return finish(data_dir, now, OK, message, len(courses))


def worst(statuses):
    """Un échec compte plus qu'un export suspect, qui compte plus qu'un succès."""
    return FAILED if FAILED in statuses else SUSPICIOUS if SUSPICIOUS in statuses else OK


def collect_all(config, data_dir, groups, *, fetch=fetch_ics, force=False, sleep=time.sleep):
    statuses = []
    for i, group in enumerate(groups):
        if i:
            sleep(config["fetch"].get("pause", DEFAULT_PAUSE))
        folder = group_dir(data_dir, group)
        try:
            statuses.append(collect(config, group, folder, fetch=fetch, force=force))
        except Exception as e:  # disque plein, fichier abîmé… : le groupe suivant doit quand même passer
            statuses.append(finish(folder, datetime.now(timezone.utc), FAILED,
                                   f"collecte interrompue ({type(e).__name__})"))
    return worst(statuses)


def setup_logging(log_path):
    log_path.parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        # le fichier pour l'historique, la sortie d'erreur pour journalctl
        handlers=[logging.FileHandler(log_path, encoding="utf-8"), logging.StreamHandler()],
    )


def main(argv=None):
    cli = argparse.ArgumentParser(description="Récupère l'emploi du temps ADE et enregistre un snapshot par groupe.")
    cli.add_argument("--group", action="append",
                     help="ne collecter que ce groupe (répétable) ; par défaut tous ceux de [groups]")
    cli.add_argument("--force", action="store_true",
                     help="enregistrer même si l'export semble suspect (vérifié à la main)")
    args = cli.parse_args(argv)

    config = load_config()
    groups = configured_groups(config)
    unknown = set(args.group or ()) - set(groups)
    if unknown:
        cli.error(f"groupe inconnu dans [groups] : {', '.join(sorted(unknown))}")
    folder = resolve_data_dir(config)
    setup_logging(folder / "collect.log")
    return collect_all(config, folder, args.group or list(groups), force=args.force)


if __name__ == "__main__":
    sys.exit(main())
