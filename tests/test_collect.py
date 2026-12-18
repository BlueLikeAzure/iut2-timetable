"""Garde-fous de la collecte : une mauvaise réponse n'écrase jamais un bon snapshot.

ADE est simulé en remplaçant urlopen dans fetch.py : fetch_ics tourne pour de vrai,
avec sa vérification « BEGIN:VCALENDAR ».
"""

import io
import json
from datetime import date, datetime, timedelta, timezone
from urllib.error import URLError

import icalendar
import pytest

import fetch
from fetch import window
from collect import FAILED, OK, SUSPICIOUS, collect, collect_all, suspicious_reason
from conftest import EXPORT_0914, EXPORT_0918
from storage import Snapshot, group_dir, load_changes, load_latest_snapshot, snapshot_paths

CONFIG = {
    "ade": {"base_url": "https://ade.example/cal.jsp", "project_id": 1},
    "groups": {"INFO1D2": 40442, "INFO1D1": 40441},
    "fetch": {"days_ahead": 120, "timeout": 15},
    "guard": {"min_ratio": 0.5},
    "diff": {"mass_threshold": 25},
}
# Le jour de l'export du 18/09, 16:18 heure de Paris
NOW = datetime(2026, 9, 18, 14, 18, tzinfo=timezone.utc)
LATER = datetime(2026, 9, 18, 17, 47, tzinfo=timezone.utc)


def ade_answers(monkeypatch, body):
    monkeypatch.setattr(fetch, "urlopen", lambda url, timeout: io.BytesIO(body))


def keep_one_event_in(n, path=EXPORT_0918):
    """Le vrai export, réduit à un événement sur n."""
    cal = icalendar.Calendar.from_ical(path.read_bytes())
    cal.subcomponents = cal.events[::n]
    return cal.to_ical()


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    """Un dossier de données qui contient déjà un bon snapshot (l'export du 18/09)."""
    ade_answers(monkeypatch, EXPORT_0918.read_bytes())
    assert collect(CONFIG, "INFO1D2", tmp_path, now=NOW) == OK
    return tmp_path


def last_run(data_dir):
    return json.loads((data_dir / "last_run.json").read_text(encoding="utf-8"))


def test_first_run_saves_snapshot(data_dir):
    assert [p.name for p in snapshot_paths(data_dir / "snapshots")] == ["2026-09-18_1418.json"]
    assert last_run(data_dir)["status"] == "ok"
    assert last_run(data_dir)["courses"] == 203


@pytest.mark.parametrize("body", [
    b"",                                                       # réponse vide
    b"<html><body>Erreur interne ADE</body></html>",           # page d'erreur HTML
    b"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nEND:VCALENDAR\r\n",    # calendrier valide mais vide
    keep_one_event_in(3),                                       # un tiers des cours seulement
])
def test_bad_response_keeps_last_good_snapshot(data_dir, monkeypatch, body):
    good = snapshot_paths(data_dir / "snapshots")
    good_bytes = good[0].read_bytes()

    ade_answers(monkeypatch, body)
    assert collect(CONFIG, "INFO1D2", data_dir, now=LATER) in (FAILED, SUSPICIOUS)

    assert snapshot_paths(data_dir / "snapshots") == good
    assert good[0].read_bytes() == good_bytes
    assert last_run(data_dir)["status"] in ("error", "suspicious")


def test_network_error(data_dir):
    def unreachable(url, timeout):
        raise URLError("Name or service not known")

    assert collect(CONFIG, "INFO1D2", data_dir, fetch=unreachable, now=LATER) == FAILED
    assert len(snapshot_paths(data_dir / "snapshots")) == 1
    assert "récupération impossible" in last_run(data_dir)["message"]


def test_force_saves_suspicious_export(data_dir, monkeypatch):
    ade_answers(monkeypatch, keep_one_event_in(3))
    assert collect(CONFIG, "INFO1D2", data_dir, now=LATER, force=True) == OK
    assert len(load_latest_snapshot(data_dir / "snapshots").courses) == 68


def test_normal_update_is_saved(data_dir, monkeypatch):
    # L'export du 14/09 a 201 cours contre 203 : petite différence, pas suspecte.
    ade_answers(monkeypatch, EXPORT_0914.read_bytes())
    assert collect(CONFIG, "INFO1D2", data_dir, now=LATER) == OK
    assert len(snapshot_paths(data_dir / "snapshots")) == 2


def test_sliding_window_is_not_suspicious(courses_0918):
    # Le 14/12, la fenêtre commence au lundi 14/12 : il ne reste qu'une semaine
    # de cours, bien moins de la moitié du snapshot précédent. Ce n'est pas
    # suspect, puisque sur la période commune rien n'a disparu.
    previous = Snapshot(path=None, fetched_at=NOW, window_start=date(2026, 9, 14),
                        window_end=date(2027, 1, 16), courses=courses_0918)
    remaining = [c for c in courses_0918 if c.date_start.date() >= date(2026, 12, 14)]
    assert 0 < len(remaining) < len(courses_0918) / 2
    assert suspicious_reason(remaining, date(2026, 12, 14), date(2027, 4, 13), previous, 0.5) is None


@pytest.mark.parametrize("today, start", [
    (date(2026, 12, 17), date(2026, 8, 1)),
    (date(2027, 3, 2), date(2026, 8, 1)),    # second semester: same academic year
    (date(2027, 7, 31), date(2026, 8, 1)),
    (date(2027, 8, 1), date(2027, 8, 1)),    # a new academic year starts
])
def test_window_starts_at_the_academic_year(today, start):
    assert window(120, today=today) == (start, today + timedelta(days=120))


def test_past_courses_cleaned_up_by_ade_are_not_suspicious(courses_0918):
    # If ADE drops the courses already given, only the days from today on are compared.
    previous = Snapshot(path=None, fetched_at=NOW, window_start=date(2026, 8, 1),
                        window_end=date(2027, 1, 16), courses=courses_0918)
    today = date(2026, 11, 2)
    upcoming = [c for c in courses_0918 if c.date_start.date() >= today]
    assert 0 < len(upcoming) < len(courses_0918) / 2
    assert suspicious_reason(upcoming, today, date(2027, 3, 2), previous, 0.5) is None


def test_changes_are_logged_after_each_snapshot(tmp_path, monkeypatch):
    ade_answers(monkeypatch, EXPORT_0914.read_bytes())
    assert collect(CONFIG, "INFO1D2", tmp_path, now=datetime(2026, 9, 14, 19, 29, tzinfo=timezone.utc)) == OK
    assert load_changes(tmp_path / "changes.json") == []  # premier snapshot : rien à comparer

    ade_answers(monkeypatch, EXPORT_0918.read_bytes())
    assert collect(CONFIG, "INFO1D2", tmp_path, now=NOW) == OK
    [entry] = load_changes(tmp_path / "changes.json")
    assert (len(entry["appeared"]), len(entry["disappeared"]), len(entry["modified"])) == (7, 1, 39)
    assert "changements : 7 apparus, 1 disparus, 39 modifiés" in last_run(tmp_path)["message"]

    # même export : snapshot enregistré, mais aucune entrée ajoutée au journal
    assert collect(CONFIG, "INFO1D2", tmp_path, now=LATER) == OK
    assert len(load_changes(tmp_path / "changes.json")) == 1


def test_no_teacher_name_in_logs(data_dir, monkeypatch, caplog, courses_0918):
    teachers = {c.teacher_name for c in courses_0918 if c.teacher_name}
    for body in (EXPORT_0914.read_bytes(), b"", keep_one_event_in(3)):
        ade_answers(monkeypatch, body)
        collect(CONFIG, "INFO1D2", data_dir, now=LATER)
        written = caplog.text + (data_dir / "last_run.json").read_text(encoding="utf-8")
        assert not any(t.lower() in written.lower() for t in teachers)


def test_each_group_has_its_own_folder_and_url(tmp_path):
    asked = []

    def ade(url, timeout):
        asked.append(url)
        return EXPORT_0918.read_bytes()

    pauses = []
    assert collect_all(CONFIG, tmp_path, ["INFO1D1", "INFO1D2"], fetch=ade, sleep=pauses.append) == OK
    assert ["resources=40441" in asked[0], "resources=40442" in asked[1]] == [True, True]
    assert pauses == [3]  # une pause entre deux requêtes, pas avant la première
    for group in ("INFO1D1", "INFO1D2"):
        assert len(snapshot_paths(group_dir(tmp_path, group) / "snapshots")) == 1
        assert last_run(group_dir(tmp_path, group))["status"] == "ok"


def test_one_failing_group_does_not_stop_the_others(tmp_path):
    def ade(url, timeout):
        if "resources=40441" in url:
            raise URLError("timed out")
        return EXPORT_0918.read_bytes()

    assert collect_all(CONFIG, tmp_path, ["INFO1D1", "INFO1D2"], fetch=ade, sleep=lambda s: None) == FAILED
    assert last_run(group_dir(tmp_path, "INFO1D1"))["status"] == "error"
    assert last_run(group_dir(tmp_path, "INFO1D2"))["status"] == "ok"
    assert len(snapshot_paths(group_dir(tmp_path, "INFO1D2") / "snapshots")) == 1
