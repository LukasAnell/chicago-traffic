from collections.abc import Callable
from datetime import UTC, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
import respx
from httpx import Response

from chicago_traffic.client import TrafficClient

CHICAGO = ZoneInfo("America/Chicago")
JST = timezone(timedelta(hours=9))

CRASHES_URL = "https://data.cityofchicago.org/resource/85ca-t3if.json"
HISTORICAL_2018_TO_2023_URL = "https://data.cityofchicago.org/resource/sxs8-h27x.json"
HISTORICAL_2024_TO_NOW_URL = "https://data.cityofchicago.org/resource/4g9f-3jbs.json"

Call = Callable[[TrafficClient, datetime, datetime | None], object]

CASES: list[tuple[str, str, Call]] = [
    (
        CRASHES_URL,
        "crash_date",
        lambda client, start, end: client.get_crashes(start, end),
    ),
    (
        HISTORICAL_2024_TO_NOW_URL,
        "time",
        lambda client, start, end: client.get_historical_speeds(start, end),
    ),
]
CASE_IDS = ["get_crashes", "get_historical_speeds"]

pytestmark = pytest.mark.filterwarnings("ignore::RuntimeWarning")


def where_clause_sent(url: str, call: Callable[[], object]) -> str:
    """Run ``call`` against an empty mocked dataset and return the $where it sent."""
    with respx.mock:
        route = respx.get(url).mock(return_value=Response(200, json=[]))
        _ = call()
        assert route.called
        return route.calls.last.request.url.params["$where"]


def expected_where(column: str, start: str, end: str) -> str:
    return f"{column} >= '{start}' AND {column} <= '{end}'"


@pytest.mark.parametrize(("url", "column", "run"), CASES, ids=CASE_IDS)
def test_naive_start_and_end_are_treated_as_chicago_wall_clock(
    url: str, column: str, run: Call
) -> None:
    where = where_clause_sent(
        url,
        lambda: run(
            TrafficClient(), datetime(2025, 1, 1, 8, 0), datetime(2025, 1, 2, 8, 0)
        ),
    )

    assert where == expected_where(column, "2025-01-01T08:00:00", "2025-01-02T08:00:00")


@pytest.mark.parametrize(("url", "column", "run"), CASES, ids=CASE_IDS)
def test_naive_start_with_default_end_does_not_raise(
    url: str, column: str, run: Call
) -> None:
    where = where_clause_sent(
        url, lambda: run(TrafficClient(), datetime(2026, 1, 1, 8, 0), None)
    )

    assert where.startswith(f"{column} >= '2026-01-01T08:00:00' AND {column} <= '")


@pytest.mark.parametrize(("url", "column", "run"), CASES, ids=CASE_IDS)
def test_aware_non_chicago_datetimes_are_converted_to_chicago(
    url: str, column: str, run: Call
) -> None:
    start = datetime(2025, 1, 2, 9, 0, tzinfo=JST)
    end = datetime(2025, 1, 3, 9, 0, tzinfo=JST)

    where = where_clause_sent(url, lambda: run(TrafficClient(), start, end))

    assert where == expected_where(column, "2025-01-01T18:00:00", "2025-01-02T18:00:00")


@pytest.mark.parametrize(("url", "column", "run"), CASES, ids=CASE_IDS)
def test_aware_chicago_datetimes_are_sent_unchanged(
    url: str, column: str, run: Call
) -> None:
    start = datetime(2025, 7, 1, 8, 0, tzinfo=CHICAGO)
    end = datetime(2025, 7, 2, 8, 0, tzinfo=CHICAGO)

    where = where_clause_sent(url, lambda: run(TrafficClient(), start, end))

    assert where == expected_where(column, "2025-07-01T08:00:00", "2025-07-02T08:00:00")


@pytest.mark.parametrize(("url", "column", "run"), CASES, ids=CASE_IDS)
def test_naive_start_with_aware_end_does_not_raise(
    url: str, column: str, run: Call
) -> None:
    start = datetime(2025, 1, 1, 0, 0)
    end = datetime(2025, 1, 2, 6, 0, tzinfo=UTC)

    where = where_clause_sent(url, lambda: run(TrafficClient(), start, end))

    assert where == expected_where(column, "2025-01-01T00:00:00", "2025-01-02T00:00:00")


@pytest.mark.parametrize(("url", "column", "run"), CASES, ids=CASE_IDS)
def test_start_after_end_across_mixed_naive_and_aware_raises_value_error(
    url: str, column: str, run: Call
) -> None:
    del column
    start = datetime(2025, 1, 2, 0, 0)
    end = datetime(2025, 1, 1, 12, 0, tzinfo=UTC)

    with respx.mock:
        route = respx.get(url).mock(return_value=Response(200, json=[]))
        with pytest.raises(ValueError):
            _ = run(TrafficClient(), start, end)
        assert not route.called


def test_historical_naive_range_spanning_boundary_queries_both_datasets() -> None:
    with respx.mock:
        legacy = respx.get(HISTORICAL_2018_TO_2023_URL).mock(
            return_value=Response(200, json=[])
        )
        current = respx.get(HISTORICAL_2024_TO_NOW_URL).mock(
            return_value=Response(200, json=[])
        )

        _ = TrafficClient().get_historical_speeds(
            datetime(2024, 1, 1), datetime(2024, 12, 1)
        )

        assert legacy.called
        assert current.called


def test_historical_routing_uses_the_instant_not_the_wall_clock() -> None:
    start = datetime(2024, 6, 10, 20, 0, tzinfo=UTC)
    end = datetime(2024, 6, 11, 4, 0, tzinfo=UTC)

    with respx.mock:
        legacy = respx.get(HISTORICAL_2018_TO_2023_URL).mock(
            return_value=Response(200, json=[])
        )
        current = respx.get(HISTORICAL_2024_TO_NOW_URL).mock(
            return_value=Response(200, json=[])
        )

        _ = TrafficClient().get_historical_speeds(start, end)

        assert legacy.called
        assert not current.called
