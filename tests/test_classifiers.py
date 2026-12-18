import pytest

from internharness.classifiers import geography


@pytest.mark.parametrize(("location", "result"), [
    ("Dublin, OH / Hybrid", "US"),
    ("Paris, TX (Onsite)", "US"),
    ("Manchester, NH 03101", "US"),
    ("London, ON / Hybrid", "Non-US"),
    ("Toronto, CA", "Non-US"),
    ("Dublin, Ireland; Dublin, OH", "Mixed"),
    ("Paris, TX / Paris, France", "Mixed"),
])
def test_geography_disambiguates_city_with_unambiguous_state_suffix(location, result):
    assert geography([location]) == result


def test_explicit_country_still_applies_to_city_with_state_suffix():
    assert geography(["Paris, TX"], country="FR") == "Non-US"
