"""Fixtures partagées : les vrais exports ADE de src/icalender/."""

from pathlib import Path

import pytest

from parser import parse_ics

ICS_DIR = Path(__file__).resolve().parent.parent / "src" / "icalender"

# long_example.ics : export du 14/09/2026, FullSemester.ics : export du 18/09/2026.
EXPORT_0914 = ICS_DIR / "long_example.ics"
EXPORT_0918 = ICS_DIR / "FullSemester.ics"
# Export du 18/11/2026 17:44, du 01/09/2026 au 31/08/2027. Les UID n'ont plus
# « enpréparation » dans le nom du projet : aucun UID commun avec septembre.
EXPORT_1118 = ICS_DIR / "2026-11-18_full_year.ics"


@pytest.fixture(scope="session")
def courses_0914():
    return parse_ics(EXPORT_0914.read_bytes())


@pytest.fixture(scope="session")
def courses_0918():
    return parse_ics(EXPORT_0918.read_bytes())


@pytest.fixture(scope="session")
def courses_1118():
    return parse_ics(EXPORT_1118.read_bytes())


@pytest.fixture(params=["courses_0914", "courses_0918", "courses_1118"])
def any_export(request):
    """Lance le test sur chacun des trois exports."""
    return request.getfixturevalue(request.param)
