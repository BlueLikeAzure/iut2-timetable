"""Forme du JSON servi par le site, et que le futur widget iOS lira tel quel.

Contrat documenté dans docs/API.md : toute modification ici doit y être reportée.
Les noms de l'API sont découplés des champs internes de Course : renommer un
champ du parser ne doit pas casser le widget.
"""

from datetime import datetime, timedelta

from diff import label, paris_day
from storage import dict_to_course

# Champ interne de Course -> nom dans l'API (pour les valeurs avant / après d'un changement)
FIELD_NAMES = {
    "date_start": "start",
    "date_end": "end",
    "location": "rooms",
    "non_assigned_classroom": "room_pending",
    "teacher_name": "teacher",
    "course_name": "course_name",
    "code": "code",
    "type_of_course": "type",
}


def iso(moment):
    """Date-heure de l'API : UTC, à la seconde (« 2026-11-19T07:00:00+00:00 »).

    Le serveur mesure ses instants à la microseconde ; les clients n'ont qu'une
    seule forme à décoder (le décodeur de dates de Swift refuse le mélange).
    """
    return moment.isoformat(timespec="seconds")


def course_json(c, recent_changes=()):
    return {
        "uid": c.uid,
        "start": iso(c.date_start),  # UTC, à convertir en heure de Paris à l'affichage
        "end": iso(c.date_end),
        "label": label(c),                  # nom court, sinon intitulé, sinon SUMMARY
        "short_name": c.short_name,
        "course_name": c.course_name,
        "summary": c.final_summary,
        "code": c.code,
        "type": c.type_of_course,
        "group": c.group,
        "rooms": c.location,
        "room_pending": c.non_assigned_classroom,
        "building": ("BR" if c.is_br else "DG") if c.location else None,
        "teacher": c.teacher_name,
        "is_exam": c.is_exam,
        "is_optional": c.is_optional,
        "has_issues": c.course_contains_issues,
        "recent_changes": list(recent_changes),
    }


def by_start(courses):
    return sorted(courses, key=lambda c: (c.date_start, c.uid))


def courses_between(snapshot, first, last, recent):
    """Cours dont le jour (à Paris) est dans [first, last]."""
    return [course_json(c, recent.get(c.uid, ())) for c in by_start(snapshot.courses)
            if first <= paris_day(c) <= last]


def current_and_next(snapshot, now):
    """Le cours en cours (ou None) et le suivant (ou None)."""
    upcoming = [c for c in by_start(snapshot.courses) if c.date_end > now]
    current = next((c for c in upcoming if c.date_start <= now), None)
    following = next((c for c in upcoming if c.date_start > now), None)
    return current, following


def change_items(entries, now, days):
    """Changements détectés ces `days` derniers jours, du plus récent au plus ancien.

    Un élément par cours touché ; au sein d'une même détection, par date du
    cours. Les cours déjà terminés sont ignorés : savoir qu'un cours passé
    avait changé de salle n'aide plus personne.
    """
    since = now - timedelta(days=days)
    items = []
    for entry in reversed(entries):  # le journal est chronologique
        detected = datetime.fromisoformat(entry["detected_at"])
        if detected < since:
            break
        detected_at = iso(detected)
        if entry["mass_change"]:
            items.append({"detected_at": detected_at, "type": "mass", "mass": entry["mass_change"]})
        touched = []  # (cours, élément)
        for kind, key in (("added", "appeared"), ("removed", "disappeared")):
            for d in entry[key]:
                c = dict_to_course(d)
                touched.append((c, {"detected_at": detected_at, "type": kind, "course": course_json(c)}))
        for m in entry["modified"]:
            c = dict_to_course(m["course"])
            touched.append((c, {
                "detected_at": detected_at,
                "type": "modified",
                "kinds": m["kinds"],
                "before": {FIELD_NAMES[f]: v["before"] for f, v in m["fields"].items()},
                "after": {FIELD_NAMES[f]: v["after"] for f, v in m["fields"].items()},
                "course": course_json(c),
            }))
        items += [item for c, item in sorted(touched, key=lambda t: (t[0].date_start, t[0].uid))
                  if c.date_end > now]
    return items


def recent_kinds(entries, now, days):
    """uid -> genres de changements récents, pour les pastilles des cartes."""
    kinds = {}
    for item in change_items(entries, now, days):
        if item["type"] == "added":
            new = ["added"]
        elif item["type"] == "modified":
            new = item["kinds"]
        else:
            continue
        known = kinds.setdefault(item["course"]["uid"], [])
        known += [k for k in new if k not in known]
    return kinds


def status_json(snapshot, last_run, now, stale_after_hours):
    fresh = snapshot is not None and now - snapshot.fetched_at < timedelta(hours=stale_after_hours)
    if last_run:  # dernière tentative de collecte, réussie ou non (data/last_run.json)
        last_run = {**last_run, "ran_at": iso(datetime.fromisoformat(last_run["ran_at"]))}
    return {
        "now": iso(now),
        "last_success_at": iso(snapshot.fetched_at) if snapshot else None,
        "courses": len(snapshot.courses) if snapshot else 0,
        "window": window_json(snapshot),
        "last_run": last_run,
        "stale": not fresh,
        "stale_after_hours": stale_after_hours,
    }


def window_json(snapshot):
    if snapshot is None:
        return None
    return {"start": snapshot.window_start.isoformat(), "end": snapshot.window_end.isoformat()}
