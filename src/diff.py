"""Détection de changements entre deux snapshots.

Pour savoir quel ancien cours correspond à quel nouveau, on apparie
(voir MATCHING_KEYS) :

1. par créneau (même début, même fin). L'UID d'ADE vaut <série>-<rang dans la
   série> : quand une séance est retirée d'une série, toutes les suivantes
   changent d'UID (le Tutorat du 15/10 retiré entre le 14/09 et le 18/09 a
   décalé les cinq séances suivantes). Le créneau, lui, ne bouge pas ;
2. puis par UID, pour les cours restants : c'est un cours déplacé ;
3. puis par heure de début : un cours raccourci, allongé ou remplacé, comme
   un « SAE » provisoire de 8h à 11h devenu « SAE1.04 » de 8h à 10h ;
4. le reste a disparu ou est apparu.

On ne compare que les cours qui comptent :

- dans la période couverte par les deux fenêtres : un cours qui sort de la
  fenêtre (la semaine passée) n'est pas supprimé, on ne le demande plus ;
- pas encore terminés : un changement dans le passé n'intéresse personne.

Usage : python src/diff.py GROUPE                    les deux derniers snapshots du groupe
        python src/diff.py ANCIEN.json NOUVEAU.json  deux snapshots précis
"""

import sys
from dataclasses import dataclass
from datetime import date, datetime

from parser import PARIS, Course
from storage import course_to_dict

# Champs qui ont un sens pour l'étudiant. Les horodatages d'export d'ADE
# (DTSTAMP, LAST-MODIFIED, ligne « Exporté le ») sont déjà écartés par le parser.
COMPARED_FIELDS = ("date_start", "date_end", "location", "non_assigned_classroom",
                   "teacher_name", "course_name", "code", "type_of_course")
# Listes comparées sans tenir compte de l'ordre : ADE peut lister les mêmes
# salles dans un autre ordre sans que rien n'ait changé.
UNORDERED_FIELDS = ("location", "course_name")


@dataclass
class Modification:
    before: Course
    after: Course
    fields: list[str]  # champs de COMPARED_FIELDS qui ont changé
    kinds: list[str]   # time_changed, room_assigned, room_removed, room_changed,
                       # teacher_changed, course_changed


@dataclass
class Diff:
    first_day: date  # période comparée
    last_day: date
    appeared: list[Course]
    disappeared: list[Course]
    modified: list[Modification]
    mass_change: str | None  # None, "replaced", "added" ou "removed"

    def is_empty(self):
        return not (self.appeared or self.disappeared or self.modified)

    def summary(self):
        """Compte rendu en une ligne, sans aucun nom : utilisable dans les logs."""
        counts = f"{len(self.appeared)} apparus, {len(self.disappeared)} disparus, {len(self.modified)} modifiés"
        return f"changement massif ({self.mass_change}) : {counts}" if self.mass_change else counts


def paris_day(course):
    """Jour du cours à Paris : c'est ce jour-là que firstDate / lastDate désignent."""
    return course.date_start.astimezone(PARIS).date()


# Clés d'appariement, essayées dans cet ordre sur les cours encore sans correspondant.
# L'UID passe avant l'heure de début : un vrai déplacement est reconnu en premier.
MATCHING_KEYS = (
    lambda c: (c.date_start, c.date_end),  # même créneau
    lambda c: c.uid,                       # même UID : cours déplacé
    lambda c: c.date_start,                # même début : fin ou contenu modifié
)


def unique_by(courses, key):
    """key(cours) -> cours, en ne gardant que les clés portées par un seul cours.

    Un groupe n'a jamais deux cours au même moment dans les exports réels ;
    si ça arrivait, ces cours passeraient simplement à la clé suivante.
    """
    groups = {}
    for c in courses:
        groups.setdefault(key(c), []).append(c)
    return {k: cs[0] for k, cs in groups.items() if len(cs) == 1}


def match(old_courses, new_courses):
    """Paires (ancien, nouveau), puis les anciens et les nouveaux restés seuls."""
    pairs = []
    old_rest, new_rest = list(old_courses), list(new_courses)
    for key in MATCHING_KEYS:
        old_keys, new_keys = unique_by(old_rest, key), unique_by(new_rest, key)
        found = [(old_keys[k], new_keys[k]) for k in old_keys.keys() & new_keys.keys()]
        pairs += found
        matched_old = {before.uid for before, _ in found}
        matched_new = {after.uid for _, after in found}
        old_rest = [c for c in old_rest if c.uid not in matched_old]
        new_rest = [c for c in new_rest if c.uid not in matched_new]
    return pairs, old_rest, new_rest


def same(field, a, b):
    if field in UNORDERED_FIELDS:
        return sorted(a) == sorted(b)
    return a == b


def change_kinds(before, after, fields):
    kinds = []
    if "date_start" in fields or "date_end" in fields:
        kinds.append("time_changed")
    if "location" in fields or "non_assigned_classroom" in fields:
        # « salle attribuée » n'a pas le même sens que « salle modifiée » :
        # l'une est une bonne nouvelle attendue, l'autre peut faire rater un cours.
        if before.non_assigned_classroom and not after.non_assigned_classroom:
            kinds.append("room_assigned")
        elif after.non_assigned_classroom and not before.non_assigned_classroom:
            kinds.append("room_removed")
        else:
            kinds.append("room_changed")
    if "teacher_name" in fields:
        kinds.append("teacher_changed")
    if "course_name" in fields or "code" in fields or "type_of_course" in fields:
        kinds.append("course_changed")
    return kinds


def mass_change_kind(appeared, disappeared, threshold):
    """Au-delà de threshold cours apparus ou disparus, un seul événement.

    - replaced : beaucoup d'apparus ET de disparus, l'emploi du temps a été
      reconstruit sur d'autres créneaux ;
    - added : une nouvelle période publiée, par exemple le semestre 2 ;
    - removed : une période retirée d'ADE.

    Quand ADE renomme son projet (le nom est encodé dans chaque UID), tous les
    UID changent mais pas les créneaux : l'appariement par créneau retrouve
    chaque cours et il n'y a aucun changement à signaler.
    """
    many_new = len(appeared) > threshold
    many_gone = len(disappeared) > threshold
    if many_new and many_gone:
        return "replaced"
    if many_new:
        return "added"
    if many_gone:
        return "removed"
    return None


def compare(old, new, mass_threshold):
    first = max(old.window_start, new.window_start)
    last = min(old.window_end, new.window_end)

    def relevant(c):
        return first <= paris_day(c) <= last and c.date_end > new.fetched_at

    pairs, old_rest, new_rest = match(old.courses, new.courses)
    appeared = [c for c in new_rest if relevant(c)]
    disappeared = [c for c in old_rest if relevant(c)]

    modified = []
    for before, after in pairs:
        if not (relevant(before) or relevant(after)):
            continue
        fields = [f for f in COMPARED_FIELDS if not same(f, getattr(before, f), getattr(after, f))]
        if fields:
            modified.append(Modification(before, after, fields, change_kinds(before, after, fields)))

    def by_date(c):
        return c.date_start, c.uid

    return Diff(
        first_day=first,
        last_day=last,
        appeared=sorted(appeared, key=by_date),
        disappeared=sorted(disappeared, key=by_date),
        modified=sorted(modified, key=lambda m: by_date(m.after)),
        mass_change=mass_change_kind(appeared, disappeared, mass_threshold),
    )


def _jsonable(value):
    return value.isoformat() if isinstance(value, datetime) else value


def to_entry(diff, old, new):
    """Une entrée du journal des changements (data/changes.json), lue par le site."""
    entry = {
        "detected_at": new.fetched_at.isoformat(),
        "previous_snapshot": old.path.name,
        "snapshot": new.path.name,
        "first_day": diff.first_day.isoformat(),
        "last_day": diff.last_day.isoformat(),
        "mass_change": None,
        "appeared": [course_to_dict(c) for c in diff.appeared],
        "disappeared": [course_to_dict(c) for c in diff.disappeared],
        "modified": [
            {
                "kinds": m.kinds,
                "fields": {f: {"before": _jsonable(getattr(m.before, f)), "after": _jsonable(getattr(m.after, f))}
                           for f in m.fields},
                "course": course_to_dict(m.after),
            }
            for m in diff.modified
        ],
    }
    if diff.mass_change:
        # Les comptes seulement, pas des centaines de cours.
        touched = diff.appeared + diff.disappeared
        entry["mass_change"] = {
            "kind": diff.mass_change,
            "appeared": len(diff.appeared),
            "disappeared": len(diff.disappeared),
            "from_day": min(map(paris_day, touched)).isoformat(),
            "to_day": max(map(paris_day, touched)).isoformat(),
        }
        entry["appeared"] = entry["disappeared"] = []
    return entry


# Affichage texte, pour la ligne de commande et un futur notifieur.
# Jamais de nom d'enseignant ici non plus.

DAYS = ["lun.", "mar.", "mer.", "jeu.", "ven.", "sam.", "dim."]
KIND_LABELS = {
    "time_changed": "horaire modifié",
    "room_assigned": "salle attribuée",
    "room_removed": "salle retirée",
    "room_changed": "salle modifiée",
    "teacher_changed": "enseignant modifié",
    "course_changed": "intitulé modifié",
}
MASS_LABELS = {
    "replaced": "emploi du temps reconstruit",
    "added": "nouvelle période publiée",
    "removed": "période retirée d'ADE",
}


def label(c):
    # nom court, sinon intitulé, sinon le SUMMARY si aucun nom n'existe
    return c.short_name or (c.course_name[0] if c.course_name else None) or c.final_summary or "?"


def when(c):
    d = c.date_start.astimezone(PARIS)
    return f"{DAYS[d.weekday()]} {d:%d/%m %H:%M}"


def span(c):
    return f"{when(c)}-{c.date_end.astimezone(PARIS):%H:%M}"


def rooms(c):
    return ", ".join(c.location) if c.location else "salle à venir"


def describe(diff):
    lines = []
    if diff.mass_change:
        lines.append(f"{MASS_LABELS[diff.mass_change]} : {len(diff.appeared)} cours apparus, "
                     f"{len(diff.disappeared)} disparus")
    else:
        lines += [f"+ {when(c)}  {label(c)}  ({rooms(c)})" for c in diff.appeared]
        lines += [f"- {when(c)}  {label(c)}  ({rooms(c)})" for c in diff.disappeared]
    for m in diff.modified:
        details = []
        for kind in m.kinds:
            text = KIND_LABELS[kind]
            if kind in ("room_assigned", "room_changed"):
                text += f" : {rooms(m.after)}"
            elif kind == "time_changed":
                text += f" (avant : {span(m.before)})"
            details.append(text)
        lines.append(f"~ {span(m.after)}  {label(m.after)} : {', '.join(details)}")
    return lines


def main(argv):
    from fetch import load_config
    from storage import (SNAPSHOTS_DIR, group_dir, load_latest_snapshot, load_previous_snapshot, load_snapshot,
                         resolve_data_dir)

    config = load_config()
    if len(argv) == 2:
        old, new = load_snapshot(argv[0]), load_snapshot(argv[1])
    elif len(argv) == 1:
        folder = group_dir(resolve_data_dir(config), argv[0]) / SNAPSHOTS_DIR
        old, new = load_previous_snapshot(folder), load_latest_snapshot(folder)
        if old is None:
            print("Il faut au moins deux snapshots dans", folder)
            return 1
    else:
        print("Usage : python src/diff.py <groupe>  ou  python src/diff.py <ancien.json> <nouveau.json>")
        return 1

    diff = compare(old, new, config["diff"]["mass_threshold"])
    print(f"{old.path.name} -> {new.path.name}, cours à venir du {diff.first_day} au {diff.last_day}")
    print(diff.summary())
    for line in describe(diff):
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
