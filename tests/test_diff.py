"""Détection de changements, sur les vrais exports du 14/09 et du 18/09."""

import json
from collections import Counter
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from diff import compare, describe, span, to_entry
from parser import PARIS
from storage import Snapshot

THRESHOLD = 25
FETCHED_0914 = datetime(2026, 9, 14, 19, 29, tzinfo=timezone.utc)  # 21:29 à Paris
FETCHED_0918 = datetime(2026, 9, 18, 14, 18, tzinfo=timezone.utc)  # 16:18 à Paris
WINDOW = (date(2026, 9, 14), date(2026, 12, 18))


def snapshot(courses, fetched_at=FETCHED_0918, window=WINDOW, name="new.json"):
    return Snapshot(Path(name), fetched_at, *window, courses)


def day(c):
    return c.date_start.astimezone(PARIS).strftime("%d/%m")


@pytest.fixture(scope="module")
def old(courses_0914):
    return snapshot(courses_0914, FETCHED_0914, name="old.json")


@pytest.fixture(scope="module")
def reference(old, courses_0918):
    return compare(old, snapshot(courses_0918), THRESHOLD)


# --- Référence : 14/09 -> 18/09 ---------------------------------------------

def test_reference_counts(reference):
    assert (len(reference.appeared), len(reference.disappeared), len(reference.modified)) == (7, 1, 39)
    assert reference.mass_change is None


def test_reference_appeared(reference):
    # les 5 contrôles de la semaine du 2 au 6/11, le protocole PAEH, un cours de SAÉ 1.03
    assert sum(c.is_exam for c in reference.appeared) == 5
    assert sorted(day(c) for c in reference.appeared if not c.is_exam) == ["04/11", "28/09"]


def test_reference_removed_tutorat_is_the_one_of_15_10(reference):
    # Par UID seul on trouverait le 17/12 supprimé et cinq séances « déplacées ».
    [gone] = reference.disappeared
    assert gone.final_summary.startswith("Tutorat") and day(gone) == "15/10"
    assert not any("time_changed" in m.kinds for m in reference.modified)


def test_reference_rooms(reference):
    kinds = Counter(k for m in reference.modified for k in m.kinds)
    assert kinds["room_assigned"] == 7
    assert kinds["room_changed"] == 5
    assert kinds["room_removed"] == 1


def test_reference_entry_is_json(reference, old, courses_0918):
    entry = to_entry(reference, old, snapshot(courses_0918))
    json.dumps(entry, ensure_ascii=False)
    assert entry["previous_snapshot"] == "old.json"
    assigned = [m for m in entry["modified"] if "room_assigned" in m["kinds"]]
    assert assigned[0]["fields"]["non_assigned_classroom"] == {"before": True, "after": False}


# --- Deux mois plus tard : 18/09 -> 18/11 -----------------------------------

FETCHED_1118 = datetime(2026, 11, 18, 16, 44, tzinfo=timezone.utc)  # 17:44 à Paris


@pytest.fixture(scope="module")
def two_months(courses_0918, courses_1118):
    new = snapshot(courses_1118, FETCHED_1118, window=(date(2026, 9, 1), date(2027, 8, 31)), name="1118.json")
    return compare(snapshot(courses_0918), new, THRESHOLD)


def test_two_months_no_uid_in_common(courses_0918, courses_1118):
    # ADE a renommé son projet entre-temps : tous les UID ont changé.
    assert not {c.uid for c in courses_0918} & {c.uid for c in courses_1118}


def test_two_months_counts(two_months):
    assert (len(two_months.appeared), len(two_months.disappeared), len(two_months.modified)) == (5, 2, 52)
    assert two_months.mass_change is None
    kinds = Counter(k for m in two_months.modified for k in m.kinds)
    assert (kinds["room_assigned"], kinds["room_changed"], kinds["time_changed"]) == (33, 19, 8)


def test_two_months_sae_placeholders_filled_in(two_months):
    # Chaque « SAE » provisoire est devenu une vraie séance, qui commence
    # à la même heure et finit plus tôt.
    shortened = [m for m in two_months.modified if "time_changed" in m.kinds]
    assert all(m.before.final_summary == "SAE" for m in shortened)
    assert all(m.after.date_start == m.before.date_start for m in shortened)
    assert all(m.after.date_end < m.before.date_end for m in shortened)


def test_two_months_moves_without_shared_uid(two_months):
    # Sans UID commun, un cours déplacé à une autre heure est vu comme retiré
    # puis ajouté : l'Éco du 30/11 17h passée au 08/12 10h, le Dev du 09/12
    # passé de 15h30 à 10h. Avec des snapshots rapprochés, les UID restent
    # stables et ce serait « horaire modifié ».
    assert sorted(span(c) for c in two_months.disappeared) == ["lun. 30/11 17:00-18:00", "mer. 09/12 15:30-17:00"]
    assert {"mar. 08/12 10:00-11:00", "mer. 09/12 10:00-11:30"} <= {span(c) for c in two_months.appeared}


def test_describe_has_no_teacher_names(reference, courses_0914, courses_0918):
    text = "\n".join(describe(reference)).lower()
    teachers = {c.teacher_name.lower() for c in courses_0914 + courses_0918 if c.teacher_name}
    assert not any(t in text for t in teachers)


# --- Règles, sur des variantes du 18/09 -------------------------------------

def future(courses):
    return [c for c in courses if c.date_start > FETCHED_0918]


def test_identical_snapshots(courses_0918):
    assert compare(snapshot(courses_0918), snapshot(courses_0918), THRESHOLD).is_empty()


def test_moved_course_keeps_its_uid(courses_0918):
    moved = future(courses_0918)[10]
    new = [replace(c, date_start=c.date_start + timedelta(days=1), date_end=c.date_end + timedelta(days=1))
           if c is moved else c for c in courses_0918]
    diff = compare(snapshot(courses_0918), snapshot(new), THRESHOLD)
    assert [(m.after.uid, m.kinds) for m in diff.modified] == [(moved.uid, ["time_changed"])]
    assert not diff.appeared and not diff.disappeared


def test_placeholder_sae_filled_in_is_a_modification(courses_0918):
    # Vu entre le 18/09 et le 18/11 : « SAE » de 8h à 11h sans salle, devenu
    # « SAE1.04 » de 8h à 10h en 015, recréé par ADE avec un autre UID.
    placeholder = next(c for c in future(courses_0918) if c.final_summary == "SAE" and c.non_assigned_classroom)
    real = replace(placeholder, uid="ADE60nouveau", date_end=placeholder.date_end - timedelta(hours=1),
                   final_summary="SAE1.04 [D] R1.05", course_name=["SAE1.04 Création d'une base de données"],
                   location=["015"], non_assigned_classroom=False)
    new = [real if c is placeholder else c for c in courses_0918]

    diff = compare(snapshot(courses_0918), snapshot(new), THRESHOLD)
    assert not diff.appeared and not diff.disappeared
    [m] = diff.modified
    assert m.kinds == ["time_changed", "room_assigned", "course_changed"]


def test_room_order_is_ignored(courses_0918):
    new = [replace(c, location=c.location[::-1]) for c in courses_0918]
    assert compare(snapshot(courses_0918), snapshot(new), THRESHOLD).is_empty()


def test_past_courses_are_ignored(courses_0918):
    past = [c for c in courses_0918 if c.date_end < FETCHED_0918]
    assert past
    new = [c for c in courses_0918 if c not in past]
    assert compare(snapshot(courses_0918), snapshot(new), THRESHOLD).is_empty()


def test_course_leaving_the_window_is_not_deleted(courses_0918):
    # Nouvelle fenêtre à partir du 05/10 : les cours d'avant n'y sont plus,
    # ils ne sont pas supprimés pour autant.
    new = [c for c in courses_0918 if c.date_start.date() >= date(2026, 10, 5)]
    diff = compare(snapshot(courses_0918), snapshot(new, window=(date(2026, 10, 5), date(2027, 2, 1))), THRESHOLD)
    assert diff.is_empty()


def test_uid_rename_is_not_a_change(courses_0918):
    # ADE renomme son projet : tous les UID changent, pas les créneaux.
    renamed = [replace(c, uid=c.uid.replace("ADE60", "ADE61")) for c in courses_0918]
    assert compare(snapshot(courses_0918), snapshot(renamed), THRESHOLD).is_empty()


def test_new_semester_is_one_event(courses_0918):
    window = (date(2026, 9, 14), date(2027, 6, 30))
    semester_2 = [replace(c, uid=c.uid + "-S2", date_start=c.date_start + timedelta(weeks=20),
                          date_end=c.date_end + timedelta(weeks=20)) for c in future(courses_0918)]
    old, new = snapshot(courses_0918, window=window), snapshot(courses_0918 + semester_2, window=window)

    diff = compare(old, new, THRESHOLD)
    assert diff.mass_change == "added"
    assert len(describe(diff)) == 1

    entry = to_entry(diff, old, new)
    assert entry["appeared"] == []
    assert entry["mass_change"]["appeared"] == len(semester_2)


def test_rebuilt_timetable_is_one_event(courses_0918):
    shifted = [replace(c, uid=c.uid + "-v2", date_start=c.date_start + timedelta(minutes=15),
                       date_end=c.date_end + timedelta(minutes=15)) for c in courses_0918]
    assert compare(snapshot(courses_0918), snapshot(shifted), THRESHOLD).mass_change == "replaced"
