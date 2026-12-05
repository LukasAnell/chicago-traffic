import re
import warnings
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
import respx
from httpx import Response

from chicago_traffic.client import TrafficClient
from chicago_traffic.models import InjurySeverity

CHICAGO = ZoneInfo("America/Chicago")
CRASHES_URL = "https://data.cityofchicago.org/resource/85ca-t3if.json"

START = datetime(2026, 1, 1, tzinfo=CHICAGO)
END = datetime(2026, 1, 2, tzinfo=CHICAGO)


def where_sent(**filters: object) -> str:
    """Run get_crashes against an empty mocked dataset and return the $where it sent."""
    with respx.mock:
        route = respx.get(CRASHES_URL).mock(return_value=Response(200, json=[]))
        with TrafficClient() as client:
            _ = client.get_crashes(START, END, **filters)  # pyright: ignore[reportArgumentType]
        assert route.called
        return route.calls.last.request.url.params["$where"]


def in_list_values(where: str, column: str) -> set[str]:
    """Return the quoted values of ``column IN ('a','b',...)`` in a $where string."""
    match = re.search(rf"{column} IN \(([^)]*)\)", where)
    assert match is not None, f"no {column} IN (...) clause in: {where}"
    return set(re.findall(r"'([^']*)'", match.group(1)))


# --- min_severity -----------------------------------------------------------------

SEVERITY_VALUES = {
    InjurySeverity.NO_INDICATION: "NO INDICATION OF INJURY",
    InjurySeverity.REPORTED_NOT_EVIDENT: "REPORTED, NOT EVIDENT",
    InjurySeverity.NONINCAPACITATING: "NONINCAPACITATING INJURY",
    InjurySeverity.INCAPACITATING: "INCAPACITATING INJURY",
    InjurySeverity.FATAL: "FATAL",
}


# The levels are ordered, so "at least X" means a comparison, not a name match
def test_injury_severity_is_ordered_from_no_injury_to_fatal():
    levels = list(InjurySeverity)

    assert levels == sorted(levels)
    assert levels[0] == InjurySeverity.NO_INDICATION
    assert levels[-1] == InjurySeverity.FATAL
    assert len(levels) == 5


# A level means "this level or worse", expressed as the dataset's own labels
@pytest.mark.parametrize("minimum", list(InjurySeverity)[1:])
def test_min_severity_selects_that_level_and_worse(minimum: InjurySeverity):
    where = where_sent(min_severity=minimum)

    expected = {label for level, label in SEVERITY_VALUES.items() if level >= minimum}
    assert in_list_values(where, "most_severe_injury") == expected


def test_min_severity_fatal_selects_only_fatal():
    where = where_sent(min_severity=InjurySeverity.FATAL)

    assert in_list_values(where, "most_severe_injury") == {"FATAL"}


# The date bounds are still there, joined to the severity clause with AND
def test_min_severity_keeps_the_date_bounds():
    where = where_sent(min_severity=InjurySeverity.INCAPACITATING)

    assert "crash_date >= '2026-01-01T00:00:00'" in where
    assert "crash_date <= '2026-01-02T00:00:00'" in where
    assert " AND most_severe_injury IN (" in where


# The lowest level would match every crash that has a severity, so no clause is sent
def test_min_severity_lowest_level_adds_no_clause():
    where = where_sent(min_severity=InjurySeverity.NO_INDICATION)

    assert "most_severe_injury" not in where


def test_no_min_severity_adds_no_clause():
    assert "most_severe_injury" not in where_sent()


# A filter makes a long range a small query, so the 7-day volume warning is skipped
def test_min_severity_suppresses_the_long_range_warning():
    with respx.mock:
        _ = respx.get(CRASHES_URL).mock(return_value=Response(200, json=[]))
        with TrafficClient() as client, warnings.catch_warnings():
            warnings.simplefilter("error")
            _ = client.get_crashes(
                START,
                datetime(2026, 3, 1, tzinfo=CHICAGO),
                min_severity=InjurySeverity.FATAL,
            )


# The lowest level filters nothing, so it must not hide the warning
def test_lowest_min_severity_still_warns_on_long_range():
    with respx.mock:
        _ = respx.get(CRASHES_URL).mock(return_value=Response(200, json=[]))
        with TrafficClient() as client, pytest.warns(RuntimeWarning):
            _ = client.get_crashes(
                START,
                datetime(2026, 3, 1, tzinfo=CHICAGO),
                min_severity=InjurySeverity.NO_INDICATION,
            )


# --- streets ----------------------------------------------------------------------


# Street names in the dataset are upper case with a suffix, e.g. "WESTERN AVE"
def test_streets_single_name():
    where = where_sent(streets=["WESTERN AVE"])

    assert in_list_values(where, "street_name") == {"WESTERN AVE"}


# Matching is case-insensitive: the name is upper-cased before it is sent
def test_streets_are_matched_case_insensitively():
    where = where_sent(streets=["western ave", "Pulaski Rd"])

    assert in_list_values(where, "street_name") == {"WESTERN AVE", "PULASKI RD"}


# Matching is exact on the full name, so there is no wildcard or prefix matching
def test_streets_use_exact_match_not_a_pattern():
    where = where_sent(streets=["82ND ST"])

    assert "LIKE" not in where.upper()
    assert in_list_values(where, "street_name") == {"82ND ST"}


def test_streets_keep_the_date_bounds():
    where = where_sent(streets=["WESTERN AVE"])

    assert "crash_date >= '2026-01-01T00:00:00'" in where
    assert "crash_date <= '2026-01-02T00:00:00'" in where
    assert " AND street_name IN (" in where


# A quote in a name is doubled, so a name can never break out of its string literal
def test_streets_escape_single_quotes():
    where = where_sent(streets=["O'Brien Ave"])

    assert "street_name IN ('O''BRIEN AVE')" in where


def test_streets_cannot_inject_extra_conditions():
    where = where_sent(streets=["X' OR 1=1 --"])

    assert "street_name IN ('X'' OR 1=1 --')" in where
    assert where.count("street_name IN") == 1


def test_no_streets_adds_no_clause():
    assert "street_name" not in where_sent()
    assert "street_name" not in where_sent(streets=None)


# An empty list is ambiguous (match nothing? match everything?), so it is rejected
def test_empty_streets_raises_value_error_without_a_request():
    with respx.mock:
        route = respx.get(CRASHES_URL).mock(return_value=Response(200, json=[]))
        with TrafficClient() as client, pytest.raises(ValueError):
            _ = client.get_crashes(START, END, streets=[])

        assert not route.called


def test_streets_and_min_severity_are_combined_with_and():
    where = where_sent(streets=["WESTERN AVE"], min_severity=InjurySeverity.FATAL)

    assert in_list_values(where, "street_name") == {"WESTERN AVE"}
    assert in_list_values(where, "most_severe_injury") == {"FATAL"}
    assert "crash_date >= '2026-01-01T00:00:00'" in where


def test_streets_suppress_the_long_range_warning():
    with respx.mock:
        _ = respx.get(CRASHES_URL).mock(return_value=Response(200, json=[]))
        with TrafficClient() as client, warnings.catch_warnings():
            warnings.simplefilter("error")
            _ = client.get_crashes(
                START, datetime(2026, 3, 1, tzinfo=CHICAGO), streets=["WESTERN AVE"]
            )
