import json
from datetime import date, datetime, timezone

import pytest

from storage import (course_to_dict, dict_to_course, load_latest_snapshot, load_previous_snapshot,
                     prune_snapshots, save_snapshot, snapshot_paths, write_json_atomic)

START, END = date(2026, 9, 14), date(2027, 1, 16)


def test_round_trip_every_course(any_export):
    for c in any_export:
        assert dict_to_course(course_to_dict(c)) == c


def test_save_then_load(tmp_path, courses_0918):
    fetched_at = datetime(2026, 9, 18, 14, 18, tzinfo=timezone.utc)
    path = save_snapshot(courses_0918, START, END, tmp_path, fetched_at=fetched_at)

    assert path.name == "2026-09-18_1418.json"
    snap = load_latest_snapshot(tmp_path)
    assert snap.fetched_at == fetched_at
    assert (snap.window_start, snap.window_end) == (START, END)
    assert sorted(snap.courses, key=lambda c: c.uid) == sorted(courses_0918, key=lambda c: c.uid)


def test_json_keeps_accents(tmp_path, courses_0918):
    path = save_snapshot(courses_0918, START, END, tmp_path)
    text = path.read_text(encoding="utf-8")
    assert "Économie durable et numérique" in text
    assert "\\u00c9" not in text


def test_latest_and_previous(tmp_path, courses_0914, courses_0918):
    assert load_latest_snapshot(tmp_path) is None
    assert load_previous_snapshot(tmp_path) is None

    save_snapshot(courses_0914, START, END, tmp_path, fetched_at=datetime(2026, 9, 14, 19, 29, tzinfo=timezone.utc))
    assert load_previous_snapshot(tmp_path) is None

    save_snapshot(courses_0918, START, END, tmp_path, fetched_at=datetime(2026, 9, 18, 14, 18, tzinfo=timezone.utc))
    assert len(load_latest_snapshot(tmp_path).courses) == 203
    assert len(load_previous_snapshot(tmp_path).courses) == 201


def test_failed_write_keeps_old_file(tmp_path):
    path = tmp_path / "status.json"
    write_json_atomic(path, {"ok": True})

    with pytest.raises(TypeError):
        write_json_atomic(path, {"pas sérialisable": object()})

    assert json.loads(path.read_text()) == {"ok": True}
    assert list(tmp_path.iterdir()) == [path]  # aucun temporaire oublié


def test_temp_files_are_not_snapshots(tmp_path, courses_0918):
    save_snapshot(courses_0918, START, END, tmp_path)
    (tmp_path / ".tmp-abc123.json").write_text("{")
    assert len(snapshot_paths(tmp_path)) == 1


def test_prune_keeps_recent_snapshots_and_the_last_two(tmp_path, courses_0918):
    taken = [datetime(2026, 10, 1, 5, 47, tzinfo=timezone.utc), datetime(2026, 11, 2, 5, 47, tzinfo=timezone.utc),
             datetime(2026, 11, 20, 5, 47, tzinfo=timezone.utc), datetime(2026, 12, 1, 5, 47, tzinfo=timezone.utc)]
    for fetched_at in taken:
        save_snapshot(courses_0918, START, END, tmp_path, fetched_at=fetched_at)

    # 30 days before 2026-12-10: only the 2026-11-20 and 2026-12-01 snapshots are recent enough.
    assert prune_snapshots(tmp_path, 30, datetime(2026, 12, 10, tzinfo=timezone.utc)) == 2
    assert [p.name for p in snapshot_paths(tmp_path)] == ["2026-11-20_0547.json", "2026-12-01_0547.json"]

    # Long after the last collection: the two latest stay, whatever their age.
    assert prune_snapshots(tmp_path, 30, datetime(2027, 6, 1, tzinfo=timezone.utc)) == 0
    assert len(snapshot_paths(tmp_path)) == 2
