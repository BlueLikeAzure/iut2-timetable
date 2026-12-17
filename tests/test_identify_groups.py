from collections import Counter

import pytest

from conftest import EXPORT_0918, EXPORT_1118
from identify_groups import dominant_group, group_counts, keep_clearest, margin, resource_ids


def test_resource_ids_from_links_and_numbers():
    link = ("https://ade.example/jsp/custom/modules/plannings/anonymous_cal.jsp"
            "?resources=40441,40442&projectId=2&calType=ical&firstDate=2026-09-01&lastDate=2027-08-31")
    assert resource_ids([link, "40443", "40442"]) == [40441, 40442, 40443]
    with pytest.raises(ValueError):
        resource_ids(["https://ade.example/cal.jsp?projectId=2"])


@pytest.mark.parametrize("export", [EXPORT_0918, EXPORT_1118])
def test_export_of_info1d2_is_recognised(export):
    # Les CM de promo mentionnent aussi INFO1D1, INFO1A1… : INFO1D2 doit rester en tête.
    assert dominant_group(group_counts(export.read_bytes())) == "INFO1D2"


def test_tie_or_empty_is_undetermined():
    assert dominant_group(Counter()) is None
    assert dominant_group(Counter({"INFO1D1": 4, "INFO1D2": 4})) is None


def test_half_group_does_not_steal_a_group():
    # Vu en vrai : 40430 (demi-groupe A = A1 + A2) donne A2 166, A1 165 ; 40436 (A2) donne A2 166, A1 159.
    half, a2 = Counter({"INFO1A2": 166, "INFO1A1": 165}), Counter({"INFO1A2": 166, "INFO1A1": 159})
    assert margin(half) == 1 and margin(a2) == 7 and margin(Counter({"INFO1A1": 3})) == 3
    found = [(40430, "INFO1A2", margin(half)), (40435, "INFO1A1", 6), (40436, "INFO1A2", margin(a2))]
    assert keep_clearest(found) == ({"INFO1A2": 40436, "INFO1A1": 40435}, [(40430, "INFO1A2")])
