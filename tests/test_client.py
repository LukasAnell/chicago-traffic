import warnings
from datetime import UTC, datetime
from typing import cast
from zoneinfo import ZoneInfo

import pytest
import respx
from httpx import Request, Response

from chicago_traffic.client import TrafficClient
from chicago_traffic.models import CrashRecord, TrafficAPIError, TrafficSegment

HISTORICAL_2018_TO_2023_URL = "https://data.cityofchicago.org/resource/sxs8-h27x.json"
HISTORICAL_2024_TO_NOW_URL = "https://data.cityofchicago.org/resource/4g9f-3jbs.json"
CRASHES_URL = "https://data.cityofchicago.org/resource/85ca-t3if.json"

CHICAGO = ZoneInfo("America/Chicago")


def make_segment(segment_id: int = 1) -> dict[str, str | None]:
    """Helper function to create a mock live-dataset traffic segment with default values."""
    return {
        "segmentid": str(segment_id),
        "street": "Cermak",
        "_direction": "EB",
        "_fromst": "California",
        "_tost": "Western",
        "_length": str(0.5),
        "_strheading": "W",
        "_comments": None,
        "start_lon": str(-87.6954340282),
        "_lif_lat": str(41.8517403632),
        "_lit_lon": str(-87.6856474998),
        "_lit_lat": str(41.8519327365),
        "_traffic": str(-1),
        "_last_updt": "2026-04-30 01:10:17.0",
    }


def make_historical_segment(segment_id: int = 1) -> dict[str, str | None]:
    """Helper function to create a mock historical-dataset traffic segment."""
    return {
        "segment_id": str(segment_id),
        "street": "Cermak",
        "direction": "EB",
        "from_street": "California",
        "to_street": "Western",
        "length": str(0.5),
        "street_heading": "W",
        "start_longitude": str(-87.6954340282),
        "start_latitude": str(41.8517403632),
        "end_longitude": str(-87.6856474998),
        "end_latitude": str(41.8519327365),
        "speed": str(-1),
        "time": "2019-04-30T01:10:17.0",
    }


def make_crash_record(
    crash_record_id: str = "abc123",
    *,
    with_location: bool = True,
    injuries_as_float_strings: bool = False,
    extra_fields: dict[str, str] | None = None,
    omit_crash_type: bool = False,
    omit_most_severe_injury: bool = False,
) -> dict[str, str | None]:
    """Helper function to create a mock crash record with default values."""

    def injury(n: int) -> str:
        return f"{n}.0" if injuries_as_float_strings else str(n)

    record: dict[str, str | None] = {
        "crash_record_id": crash_record_id,
        "crash_date": "2026-04-30T14:22:00.0",
        "date_police_notified": "2026-04-30T15:00:00.0",
        "posted_speed_limit": str(30),
        "traffic_control_device": "TRAFFIC SIGNAL",
        "device_condition": "FUNCTIONING PROPERLY",
        "weather_condition": "CLEAR",
        "lighting_condition": "DAYLIGHT",
        "first_crash_type": "REAR END",
        "trafficway_type": "ONE-WAY",
        "alignment": "STRAIGHT AND LEVEL",
        "roadway_surface_cond": "DRY",
        "road_defect": "NO DEFECTS",
        "damage": "$500 OR LESS",
        "prim_contributory_cause": "FOLLOWING TOO CLOSELY",
        "sec_contributory_cause": "UNABLE TO DETERMINE",
        "street_no": str(6220),
        "street_direction": "W",
        "street_name": "CERMAK RD",
        "beat_of_occurrence": str(331),
        "num_units": str(2),
        "crash_month": str(4),
        "crash_hour": str(14),
        "crash_day_of_week": str(5),
        "injuries_total": injury(0),
        "injuries_fatal": injury(0),
        "injuries_incapacitating": injury(0),
        "injuries_non_incapacitating": injury(0),
        "injuries_reported_not_evident": injury(0),
        "injuries_no_indication": injury(2),
        "injuries_unknown": injury(0),
    }

    if with_location:
        record["latitude"] = str(41.8517403632)
        record["longitude"] = str(-87.6954340282)

    if not omit_crash_type:
        record["crash_type"] = "NO INJURY / DRIVE AWAY"

    if not omit_most_severe_injury:
        record["most_severe_injury"] = "NO INDICATION OF INJURY"

    if extra_fields:
        record.update(extra_fields)

    return record


# Single page
def test_single_page():
    with respx.mock:
        _ = respx.get("https://data.cityofchicago.org/resource/n4j6-wkkf.json").mock(
            return_value=Response(
                200,
                json=[make_segment(i) for i in range(1, 6)],
            )
        )

        with TrafficClient() as client:
            segments: list[TrafficSegment] = client.get_live_speeds()

            assert len(respx.calls) == 1
            assert len(segments) == 5
            assert segments[0].street == "Cermak"
            assert segments[0].current_speed == -1.0


# Multi-page
def test_multi_page():
    with respx.mock:
        _ = respx.get("https://data.cityofchicago.org/resource/n4j6-wkkf.json").mock(
            side_effect=[
                Response(
                    200,
                    json=[make_segment(i) for i in range(1000)],
                ),
                Response(
                    200,
                    json=[make_segment(i) for i in range(250)],
                ),
            ]
        )

        with TrafficClient() as client:
            segments: list[TrafficSegment] = client.get_live_speeds()

            assert len(respx.calls) == 2
            assert len(segments) == 1250


# Exact multiple
def test_exact_multiple():
    with respx.mock:
        _ = respx.get("https://data.cityofchicago.org/resource/n4j6-wkkf.json").mock(
            side_effect=[
                Response(
                    200,
                    json=[make_segment(i) for i in range(1000)],
                ),
                Response(
                    200,
                    json=[],
                ),
            ]
        )

        with TrafficClient() as client:
            segments: list[TrafficSegment] = client.get_live_speeds()

            assert len(respx.calls) == 2
            assert len(segments) == 1000


# Empty dataset
def test_empty_dataset():
    with respx.mock:
        _ = respx.get("https://data.cityofchicago.org/resource/n4j6-wkkf.json").mock(
            return_value=Response(
                200,
                json=[],
            )
        )

        with TrafficClient() as client:
            segments: list[TrafficSegment] = client.get_live_speeds()

            assert len(respx.calls) == 1
            assert segments == []


# HTTP error on first page
def test_http_error_first_page():
    with respx.mock:
        _ = respx.get("https://data.cityofchicago.org/resource/n4j6-wkkf.json").mock(
            return_value=Response(
                500,
            )
        )

        # uses pytest.raises to make sure that TrafficAPIError is raised when the request returns a 500 error
        with TrafficClient() as client, pytest.raises(TrafficAPIError):
            _ = client.get_live_speeds()


# HTTP error mid-pagination
def test_http_error_mid_pagination():
    with respx.mock:
        _ = respx.get("https://data.cityofchicago.org/resource/n4j6-wkkf.json").mock(
            side_effect=[
                Response(
                    200,
                    json=[make_segment(i) for i in range(1000)],
                ),
                Response(
                    500,
                ),
            ]
        )

        with TrafficClient() as client, pytest.raises(TrafficAPIError):
            _ = client.get_live_speeds()


# Malformed row on page 2
def test_malformed_row_skipped_with_warning():
    with respx.mock:
        _ = respx.get("https://data.cityofchicago.org/resource/n4j6-wkkf.json").mock(
            side_effect=[
                Response(
                    200,
                    json=[make_segment(i) for i in range(1000)],
                ),
                Response(
                    200,
                    json=[{"malformed": "row"}],
                ),
            ]
        )

        with TrafficClient() as client, pytest.warns(RuntimeWarning):
            _ = client.get_live_speeds()


# Correct $offset values sent
def test_correct_offset():
    with respx.mock:
        _ = respx.get("https://data.cityofchicago.org/resource/n4j6-wkkf.json").mock(
            side_effect=[
                Response(
                    200,
                    json=[make_segment(i) for i in range(1000)],
                ),
                Response(
                    200,
                    json=[make_segment(i) for i in range(250)],
                ),
            ]
        )

        with TrafficClient() as client:
            _ = client.get_live_speeds()

            request: Request = cast(Request, respx.calls[0].request)
            assert request.url.params["$offset"] == "0"
            assert request.url.params["$limit"] == "1000"

            request = cast(Request, respx.calls[1].request)
            assert request.url.params["$offset"] == "1000"
            assert request.url.params["$limit"] == "1000"


# has_data property
def test_has_data_true():
    # segment with current_speed != -1, so has_data is True
    segment: dict[str, str | None] = make_segment()
    segment["_traffic"] = str(25.0)

    with respx.mock:
        _ = respx.get("https://data.cityofchicago.org/resource/n4j6-wkkf.json").mock(
            return_value=Response(
                200,
                json=[segment],
            )
        )

        with TrafficClient() as client:
            segments: list[TrafficSegment] = client.get_live_speeds()

            assert len(respx.calls) == 1
            assert len(segments) == 1
            assert segments[0].current_speed == 25.0
            assert segments[0].has_data is True


def test_has_data_false():
    # segment with current_speed == -1, so has_data is False
    segment: dict[str, str | None] = make_segment()
    segment["_traffic"] = str(-1.0)

    with respx.mock:
        _ = respx.get("https://data.cityofchicago.org/resource/n4j6-wkkf.json").mock(
            return_value=Response(
                200,
                json=[segment],
            )
        )

        with TrafficClient() as client:
            segments: list[TrafficSegment] = client.get_live_speeds()

            assert len(respx.calls) == 1
            assert len(segments) == 1
            assert segments[0].current_speed == -1.0
            assert segments[0].has_data is False


# Range is fully before the boundary so only the 2018-2023 dataset is queried
def test_historical_routes_to_legacy_dataset_only():
    with respx.mock:
        legacy_route = respx.get(HISTORICAL_2018_TO_2023_URL).mock(
            return_value=Response(
                200, json=[make_historical_segment(i) for i in range(1, 4)]
            )
        )
        current_route = respx.get(HISTORICAL_2024_TO_NOW_URL).mock(
            return_value=Response(200, json=[])
        )

        with TrafficClient() as client:
            segments: list[TrafficSegment] = client.get_historical_speeds(
                start=datetime(2019, 1, 1, tzinfo=CHICAGO),
                end=datetime(2019, 1, 2, tzinfo=CHICAGO),
            )

            assert legacy_route.called
            assert not current_route.called
            assert len(segments) == 3


# Range after the boundary, only the 2024-now dataset is queried
def test_historical_routes_to_current_dataset_only():
    with respx.mock:
        legacy_route = respx.get(HISTORICAL_2018_TO_2023_URL).mock(
            return_value=Response(200, json=[])
        )
        current_route = respx.get(HISTORICAL_2024_TO_NOW_URL).mock(
            return_value=Response(
                200, json=[make_historical_segment(i) for i in range(1, 4)]
            )
        )

        with TrafficClient() as client:
            segments: list[TrafficSegment] = client.get_historical_speeds(
                start=datetime(2025, 1, 1, tzinfo=CHICAGO),
                end=datetime(2025, 1, 2, tzinfo=CHICAGO),
            )

            assert not legacy_route.called
            assert current_route.called
            assert len(segments) == 3


# Range goes over the 2023-2024 foundary, so both datasets are queried and results combine
def test_historical_boundary_queries_both_datasets():
    with respx.mock:
        legacy_route = respx.get(HISTORICAL_2018_TO_2023_URL).mock(
            return_value=Response(
                200, json=[make_historical_segment(i) for i in range(1, 3)]
            )
        )
        current_route = respx.get(HISTORICAL_2024_TO_NOW_URL).mock(
            return_value=Response(
                200, json=[make_historical_segment(i) for i in range(3, 7)]
            )
        )

        with TrafficClient() as client:
            segments: list[TrafficSegment] = client.get_historical_speeds(
                start=datetime(2024, 1, 1, tzinfo=CHICAGO),
                end=datetime(2024, 12, 1, tzinfo=CHICAGO),
            )

            assert legacy_route.called
            assert current_route.called
            assert len(segments) == 6


# $where clause contains correctly formatted start/end bounds
def test_historical_where_clause_date_bounds():
    with respx.mock:
        route = respx.get(HISTORICAL_2018_TO_2023_URL).mock(
            return_value=Response(200, json=[])
        )

        with TrafficClient() as client:
            _ = client.get_historical_speeds(
                start=datetime(2019, 3, 1, 8, 30, 0, tzinfo=CHICAGO),
                end=datetime(2019, 3, 2, 9, 0, 0, tzinfo=CHICAGO),
            )

            request: Request = cast(Request, route.calls[0].request)
            where = request.url.params["$where"]
            assert "time >= '2019-03-01T08:30:00'" in where
            assert "time <= '2019-03-02T09:00:00'" in where
            assert "segment_id IN" not in where


# $where clause includes segmentid IN(...) when segment_ids is provided
def test_historical_where_clause_segment_ids():
    with respx.mock:
        route = respx.get(HISTORICAL_2018_TO_2023_URL).mock(
            return_value=Response(200, json=[])
        )

        with TrafficClient() as client:
            _ = client.get_historical_speeds(
                start=datetime(2019, 3, 1, tzinfo=CHICAGO),
                end=datetime(2019, 3, 2, tzinfo=CHICAGO),
                segment_ids=[101, 202, 303],
            )

            request: Request = cast(Request, route.calls[0].request)
            where = request.url.params["$where"]
            assert "segment_id IN (101,202,303)" in where


# Range > 7 days with no segment_ids raises a RuntimeWarning
def test_historical_warns_on_long_range_without_segment_ids():
    with respx.mock:
        _ = respx.get(HISTORICAL_2018_TO_2023_URL).mock(
            return_value=Response(200, json=[])
        )

        with TrafficClient() as client, pytest.warns(RuntimeWarning):
            _ = client.get_historical_speeds(
                start=datetime(2019, 1, 1, tzinfo=CHICAGO),
                end=datetime(2019, 2, 1, tzinfo=CHICAGO),
            )


# Range > 7 days but segment_ids provided doesn't raise a warning
def test_historical_no_warning_when_segment_ids_provided():
    with respx.mock:
        _ = respx.get(HISTORICAL_2018_TO_2023_URL).mock(
            return_value=Response(200, json=[])
        )

        with TrafficClient() as client, warnings.catch_warnings():
            warnings.simplefilter("error", RuntimeWarning)
            _ = client.get_historical_speeds(
                start=datetime(2019, 1, 1, tzinfo=CHICAGO),
                end=datetime(2019, 2, 1, tzinfo=CHICAGO),
                segment_ids=[101],
            )


# Range <= 7 days with no segment_ids, no warning
def test_historical_no_warning_when_range_short():
    with respx.mock:
        _ = respx.get(HISTORICAL_2018_TO_2023_URL).mock(
            return_value=Response(200, json=[])
        )

        with TrafficClient() as client, warnings.catch_warnings():
            warnings.simplefilter("error", RuntimeWarning)
            _ = client.get_historical_speeds(
                start=datetime(2019, 1, 1, tzinfo=CHICAGO),
                end=datetime(2019, 1, 3, tzinfo=CHICAGO),
            )


# start >= end raises ValueError before any request is made
def test_historical_start_after_end_raises_value_error():
    with respx.mock:
        route = respx.get(HISTORICAL_2018_TO_2023_URL).mock(
            return_value=Response(200, json=[])
        )

        with TrafficClient() as client:
            with pytest.raises(ValueError):
                _ = client.get_historical_speeds(
                    start=datetime(2019, 1, 2, tzinfo=CHICAGO),
                    end=datetime(2019, 1, 1, tzinfo=CHICAGO),
                )

            assert not route.called


def test_historical_start_equal_end_raises_value_error():
    with respx.mock, TrafficClient() as client, pytest.raises(ValueError):
        same = datetime(2019, 1, 1, tzinfo=CHICAGO)
        _ = client.get_historical_speeds(start=same, end=same)


# end defaults to "now" when not specified
def test_historical_end_defaults_to_now():
    with respx.mock:
        route = respx.get(HISTORICAL_2024_TO_NOW_URL).mock(
            return_value=Response(200, json=[])
        )

        with TrafficClient() as client:
            before = datetime.now(CHICAGO)
            _ = client.get_historical_speeds(start=datetime(2026, 1, 1, tzinfo=CHICAGO))
            after = datetime.now(CHICAGO)

            request: Request = cast(Request, route.calls[0].request)
            where = request.url.params["$where"]

            # extract the end bound and check it falls within [before, after]
            end_str = where.split("<= '")[1].split("'")[0]
            end_value = datetime.strptime(end_str, "%Y-%m-%dT%H:%M:%S").replace(
                tzinfo=CHICAGO
            )
            assert before.replace(microsecond=0) <= end_value <= after


# HTTP error on the only dataset in range throws a TrafficAPIError, with no partial data
def test_historical_http_error_single_dataset():
    with respx.mock:
        _ = respx.get(HISTORICAL_2018_TO_2023_URL).mock(return_value=Response(500))

        with TrafficClient() as client, pytest.raises(TrafficAPIError):
            _ = client.get_historical_speeds(
                start=datetime(2019, 1, 1, tzinfo=CHICAGO),
                end=datetime(2019, 1, 2, tzinfo=CHICAGO),
            )


# HTTP error on the second dataset when straddling throws TrafficAPIError, no partial data
def test_historical_http_error_second_dataset_no_partial_results():
    with respx.mock:
        _ = respx.get(HISTORICAL_2018_TO_2023_URL).mock(
            return_value=Response(
                200, json=[make_historical_segment(i) for i in range(1, 4)]
            )
        )
        _ = respx.get(HISTORICAL_2024_TO_NOW_URL).mock(return_value=Response(500))

        with TrafficClient() as client, pytest.raises(TrafficAPIError):
            _ = client.get_historical_speeds(
                start=datetime(2024, 1, 1, tzinfo=CHICAGO),
                end=datetime(2024, 12, 1, tzinfo=CHICAGO),
            )


# HTTP error mid-pagination within a single dataset
def test_historical_http_error_mid_pagination():
    with respx.mock:
        _ = respx.get(HISTORICAL_2018_TO_2023_URL).mock(
            side_effect=[
                Response(200, json=[make_historical_segment(i) for i in range(1000)]),
                Response(500),
            ]
        )

        with TrafficClient() as client, pytest.raises(TrafficAPIError):
            _ = client.get_historical_speeds(
                start=datetime(2019, 1, 1, tzinfo=CHICAGO),
                end=datetime(2019, 6, 1, tzinfo=CHICAGO),
                segment_ids=[1],
            )


# Pagination within a single historical dataset
def test_historical_pagination_within_one_dataset():
    with respx.mock:
        _ = respx.get(HISTORICAL_2018_TO_2023_URL).mock(
            side_effect=[
                Response(200, json=[make_historical_segment(i) for i in range(1000)]),
                Response(200, json=[make_historical_segment(i) for i in range(250)]),
            ]
        )

        with TrafficClient() as client:
            segments: list[TrafficSegment] = client.get_historical_speeds(
                start=datetime(2019, 1, 1, tzinfo=CHICAGO),
                end=datetime(2019, 6, 1, tzinfo=CHICAGO),
                segment_ids=[1],
            )

            assert len(segments) == 1250


# Offset resets to 0 for each dataset when the data range goes over the boundary
def test_historical_offset_resets_per_dataset():
    with respx.mock:
        legacy_route = respx.get(HISTORICAL_2018_TO_2023_URL).mock(
            side_effect=[
                Response(200, json=[make_historical_segment(i) for i in range(1000)]),
                Response(200, json=[make_historical_segment(i) for i in range(50)]),
            ]
        )
        current_route = respx.get(HISTORICAL_2024_TO_NOW_URL).mock(
            return_value=Response(
                200, json=[make_historical_segment(i) for i in range(10)]
            )
        )

        with TrafficClient() as client:
            _ = client.get_historical_speeds(
                start=datetime(2024, 1, 1, tzinfo=CHICAGO),
                end=datetime(2024, 12, 1, tzinfo=CHICAGO),
            )

            legacy_first = cast(Request, legacy_route.calls[0].request)
            legacy_second = cast(Request, legacy_route.calls[1].request)
            current_first = cast(Request, current_route.calls[0].request)

            assert legacy_first.url.params["$offset"] == "0"
            assert legacy_second.url.params["$offset"] == "1000"
            assert current_first.url.params["$offset"] == "0"


# Malformed row in historical data is skipped with a warning, same as get_live_speeds()
def test_historical_malformed_row_skipped_with_warning():
    with respx.mock:
        _ = respx.get(HISTORICAL_2018_TO_2023_URL).mock(
            return_value=Response(200, json=[{"malformed": "row"}])
        )

        with TrafficClient() as client:
            with pytest.warns(RuntimeWarning):
                segments: list[TrafficSegment] = client.get_historical_speeds(
                    start=datetime(2019, 1, 1, tzinfo=CHICAGO),
                    end=datetime(2019, 1, 2, tzinfo=CHICAGO),
                    segment_ids=[1],
                )

            assert segments == []


# Single page
def test_crashes_single_page():
    with respx.mock:
        _ = respx.get(CRASHES_URL).mock(
            return_value=Response(
                200,
                json=[make_crash_record(str(i)) for i in range(5)],
            )
        )

        with TrafficClient() as client:
            crashes: list[CrashRecord] = client.get_crashes(
                start=datetime(2026, 4, 1, tzinfo=CHICAGO),
                end=datetime(2026, 4, 2, tzinfo=CHICAGO),
            )

            assert len(respx.calls) == 1
            assert len(crashes) == 5
            assert crashes[0].street_name == "CERMAK RD"
            assert crashes[0].posted_speed_limit == 30


# Multi-page pagination
def test_crashes_multi_page():
    with respx.mock:
        _ = respx.get(CRASHES_URL).mock(
            side_effect=[
                Response(200, json=[make_crash_record(str(i)) for i in range(1000)]),
                Response(200, json=[make_crash_record(str(i)) for i in range(250)]),
            ]
        )

        with TrafficClient() as client:
            crashes: list[CrashRecord] = client.get_crashes(
                start=datetime(2026, 1, 1, tzinfo=CHICAGO),
                end=datetime(2026, 1, 2, tzinfo=CHICAGO),
            )

            assert len(respx.calls) == 2
            assert len(crashes) == 1250


# Exact multiple of page size stops after empty page
def test_crashes_exact_multiple():
    with respx.mock:
        _ = respx.get(CRASHES_URL).mock(
            side_effect=[
                Response(200, json=[make_crash_record(str(i)) for i in range(1000)]),
                Response(200, json=[]),
            ]
        )

        with TrafficClient() as client:
            crashes: list[CrashRecord] = client.get_crashes(
                start=datetime(2026, 1, 1, tzinfo=CHICAGO),
                end=datetime(2026, 1, 2, tzinfo=CHICAGO),
            )

            assert len(respx.calls) == 2
            assert len(crashes) == 1000


# Empty dataset
def test_crashes_empty_dataset():
    with respx.mock:
        _ = respx.get(CRASHES_URL).mock(return_value=Response(200, json=[]))

        with TrafficClient() as client:
            crashes: list[CrashRecord] = client.get_crashes(
                start=datetime(2026, 1, 1, tzinfo=CHICAGO),
                end=datetime(2026, 1, 2, tzinfo=CHICAGO),
            )

            assert len(respx.calls) == 1
            assert crashes == []


# HTTP error on first page
def test_crashes_http_error_first_page():
    with respx.mock:
        _ = respx.get(CRASHES_URL).mock(return_value=Response(500))

        with TrafficClient() as client, pytest.raises(TrafficAPIError):
            _ = client.get_crashes(
                start=datetime(2026, 1, 1, tzinfo=CHICAGO),
                end=datetime(2026, 1, 2, tzinfo=CHICAGO),
            )


# HTTP error mid-pagination
def test_crashes_http_error_mid_pagination():
    with respx.mock:
        _ = respx.get(CRASHES_URL).mock(
            side_effect=[
                Response(200, json=[make_crash_record(str(i)) for i in range(1000)]),
                Response(500),
            ]
        )

        with TrafficClient() as client, pytest.raises(TrafficAPIError):
            _ = client.get_crashes(
                start=datetime(2026, 1, 1, tzinfo=CHICAGO),
                end=datetime(2026, 1, 10, tzinfo=CHICAGO),
            )


# Correct $offset/$limit values sent across pages
def test_crashes_correct_offset():
    with respx.mock:
        _ = respx.get(CRASHES_URL).mock(
            side_effect=[
                Response(200, json=[make_crash_record(str(i)) for i in range(1000)]),
                Response(200, json=[make_crash_record(str(i)) for i in range(250)]),
            ]
        )

        with TrafficClient() as client:
            _ = client.get_crashes(
                start=datetime(2026, 1, 1, tzinfo=CHICAGO),
                end=datetime(2026, 1, 10, tzinfo=CHICAGO),
            )

            request: Request = cast(Request, respx.calls[0].request)
            assert request.url.params["$offset"] == "0"
            assert request.url.params["$limit"] == "1000"

            request = cast(Request, respx.calls[1].request)
            assert request.url.params["$offset"] == "1000"
            assert request.url.params["$limit"] == "1000"


# $where clause uses crash_date with correct start/end format
def test_crashes_where_clause_date_range():
    with respx.mock:
        route = respx.get(CRASHES_URL).mock(return_value=Response(200, json=[]))

        with TrafficClient() as client:
            _ = client.get_crashes(
                start=datetime(2026, 3, 1, 8, 30, 0, tzinfo=CHICAGO),
                end=datetime(2026, 3, 2, 9, 0, 0, tzinfo=CHICAGO),
            )

            request: Request = cast(Request, route.calls[0].request)
            where = request.url.params["$where"]
            assert "crash_date >= '2026-03-01T08:30:00'" in where
            assert "crash_date <= '2026-03-02T09:00:00'" in where


# Range > 7 days raises a warning
def test_crashes_warns_on_long_range():
    with respx.mock:
        _ = respx.get(CRASHES_URL).mock(return_value=Response(200, json=[]))

        with TrafficClient() as client, pytest.warns(RuntimeWarning):
            _ = client.get_crashes(
                start=datetime(2026, 1, 1, tzinfo=CHICAGO),
                end=datetime(2026, 2, 1, tzinfo=CHICAGO),
            )


# Range <= 7 days does not warn
def test_crashes_no_warning_when_range_short():
    with respx.mock:
        _ = respx.get(CRASHES_URL).mock(return_value=Response(200, json=[]))

        with TrafficClient() as client, warnings.catch_warnings():
            warnings.simplefilter("error", RuntimeWarning)
            _ = client.get_crashes(
                start=datetime(2026, 1, 1, tzinfo=CHICAGO),
                end=datetime(2026, 1, 3, tzinfo=CHICAGO),
            )


# start >= end raises ValueError before any request is made
def test_crashes_start_after_end_raises_value_error():
    with respx.mock:
        route = respx.get(CRASHES_URL).mock(return_value=Response(200, json=[]))

        with TrafficClient() as client:
            with pytest.raises(ValueError):
                _ = client.get_crashes(
                    start=datetime(2026, 1, 2, tzinfo=CHICAGO),
                    end=datetime(2026, 1, 1, tzinfo=CHICAGO),
                )

            assert not route.called


def test_crashes_start_equal_end_raises_value_error():
    with respx.mock, TrafficClient() as client, pytest.raises(ValueError):
        same = datetime(2026, 1, 1, tzinfo=CHICAGO)
        _ = client.get_crashes(start=same, end=same)


# end defaults to "now" when not specified
def test_crashes_end_defaults_to_now():
    with respx.mock:
        route = respx.get(CRASHES_URL).mock(return_value=Response(200, json=[]))

        with TrafficClient() as client:
            before = datetime.now(CHICAGO)
            _ = client.get_crashes(start=datetime(2026, 7, 1, tzinfo=CHICAGO))
            after = datetime.now(CHICAGO)

            request: Request = cast(Request, route.calls[0].request)
            where = request.url.params["$where"]
            end_str = where.split("<= '")[1].split("'")[0]
            end_value = datetime.strptime(end_str, "%Y-%m-%dT%H:%M:%S").replace(
                tzinfo=CHICAGO
            )
            assert before.replace(microsecond=0) <= end_value <= after


# A malformed row is skipped with a warning, and the rest of page still parsed
def test_crashes_malformed_row_skipped_with_warning():
    with respx.mock:
        _ = respx.get(CRASHES_URL).mock(
            return_value=Response(
                200,
                json=[make_crash_record("good"), {"malformed": "row"}],
            )
        )

        with TrafficClient() as client:
            with pytest.warns(RuntimeWarning):
                crashes: list[CrashRecord] = client.get_crashes(
                    start=datetime(2026, 1, 1, tzinfo=CHICAGO),
                    end=datetime(2026, 1, 2, tzinfo=CHICAGO),
                )

            assert len(crashes) == 1
            assert crashes[0].crash_record_id == "good"


# Some older injury counts are formatted as floats, so have to make sure they're parsed correctly instead of being skipped
def test_crashes_injuries_as_float_strings_parsed_correctly():
    with respx.mock:
        _ = respx.get(CRASHES_URL).mock(
            return_value=Response(
                200,
                json=[make_crash_record("old-record", injuries_as_float_strings=True)],
            )
        )

        with TrafficClient() as client:
            with warnings.catch_warnings():
                warnings.simplefilter("error", RuntimeWarning)
                crashes: list[CrashRecord] = client.get_crashes(
                    start=datetime(2026, 1, 1, tzinfo=CHICAGO),
                    end=datetime(2026, 1, 2, tzinfo=CHICAGO),
                )

            assert len(crashes) == 1
            assert crashes[0].injuries.no_indication == 2
            assert crashes[0].injuries.total == 0


# Location is populated when both latitude and longitude are present
def test_crashes_location_present():
    with respx.mock:
        _ = respx.get(CRASHES_URL).mock(
            return_value=Response(200, json=[make_crash_record(with_location=True)])
        )

        with TrafficClient() as client:
            crashes: list[CrashRecord] = client.get_crashes(
                start=datetime(2026, 1, 1, tzinfo=CHICAGO),
                end=datetime(2026, 1, 2, tzinfo=CHICAGO),
            )

            assert crashes[0].location is not None
            assert crashes[0].location.latitude == pytest.approx(41.8517403632)
            assert crashes[0].location.longitude == pytest.approx(-87.6954340282)


# Location is None when latitude/longitude are absent
def test_crashes_location_absent():
    with respx.mock:
        _ = respx.get(CRASHES_URL).mock(
            return_value=Response(200, json=[make_crash_record(with_location=False)])
        )

        with TrafficClient() as client:
            with warnings.catch_warnings():
                warnings.simplefilter("error", RuntimeWarning)
                crashes: list[CrashRecord] = client.get_crashes(
                    start=datetime(2026, 1, 1, tzinfo=CHICAGO),
                    end=datetime(2026, 1, 2, tzinfo=CHICAGO),
                )

            assert len(crashes) == 1
            assert crashes[0].location is None


# crash_type and most_severe_injury are None when not supplied
def test_crashes_optional_severity_fields_absent():
    with respx.mock:
        _ = respx.get(CRASHES_URL).mock(
            return_value=Response(
                200,
                json=[
                    make_crash_record(
                        omit_crash_type=True, omit_most_severe_injury=True
                    )
                ],
            )
        )

        with TrafficClient() as client:
            with warnings.catch_warnings():
                warnings.simplefilter("error", RuntimeWarning)
                crashes: list[CrashRecord] = client.get_crashes(
                    start=datetime(2026, 1, 1, tzinfo=CHICAGO),
                    end=datetime(2026, 1, 2, tzinfo=CHICAGO),
                )

            assert crashes[0].crash_type is None
            assert crashes[0].most_severe_injury is None


# Not-commonly populated fields fields land in extra field, not on named attributes
def test_crashes_extra_fields_captured():
    with respx.mock:
        _ = respx.get(CRASHES_URL).mock(
            return_value=Response(
                200,
                json=[
                    make_crash_record(
                        extra_fields={
                            "hit_and_run_i": "Y",
                            "lane_cnt": "2",
                            "report_type": "ON SCENE",
                        }
                    )
                ],
            )
        )

        with TrafficClient() as client:
            crashes: list[CrashRecord] = client.get_crashes(
                start=datetime(2026, 1, 1, tzinfo=CHICAGO),
                end=datetime(2026, 1, 2, tzinfo=CHICAGO),
            )

            assert crashes[0].extra["hit_and_run_i"] == "Y"
            assert crashes[0].extra["lane_cnt"] == "2"
            assert crashes[0].extra["report_type"] == "ON SCENE"

            # make sure named fields don't show up in extra field
            assert "crash_record_id" not in crashes[0].extra
            assert "street_name" not in crashes[0].extra
            assert "latitude" not in crashes[0].extra
            assert "longitude" not in crashes[0].extra


# Make sure the API response's GeoJSON field called "location" doesn't get included in the extra field
def test_crashes_geojson_location_field_excluded_from_extra():
    with respx.mock:
        record: dict[str, object] = {**make_crash_record()}
        record["location"] = {
            "type": "Point",
            "coordinates": [-87.678429350884, 41.937293154381],
        }

        _ = respx.get(CRASHES_URL).mock(return_value=Response(200, json=[record]))

        with TrafficClient() as client:
            crashes: list[CrashRecord] = client.get_crashes(
                start=datetime(2026, 1, 1, tzinfo=CHICAGO),
                end=datetime(2026, 1, 2, tzinfo=CHICAGO),
            )

            assert "location" not in crashes[0].extra


# Live segment timestamps use a fixed America/Chicago tzinfo
def test_live_segment_last_updated_uses_fixed_chicago_timezone():
    with respx.mock:
        _ = respx.get("https://data.cityofchicago.org/resource/n4j6-wkkf.json").mock(
            return_value=Response(200, json=[make_segment()])
        )

        with TrafficClient() as client:
            segments: list[TrafficSegment] = client.get_live_speeds()

            assert segments[0].last_updated.tzinfo == ZoneInfo("America/Chicago")


# Historical segment timestamps use a fixed America/Chicago tzinfo
def test_historical_segment_last_updated_uses_fixed_chicago_timezone():
    with respx.mock:
        _ = respx.get(HISTORICAL_2018_TO_2023_URL).mock(
            return_value=Response(200, json=[make_historical_segment()])
        )

        with TrafficClient() as client:
            segments: list[TrafficSegment] = client.get_historical_speeds(
                start=datetime(2019, 1, 1, tzinfo=CHICAGO),
                end=datetime(2019, 1, 2, tzinfo=CHICAGO),
            )

            assert segments[0].last_updated.tzinfo == ZoneInfo("America/Chicago")


# Crash record timestamps (crash_date and date_police_notified) use a fixed America/Chicago tzinfo
def test_crash_dates_use_fixed_chicago_timezone():
    with respx.mock:
        _ = respx.get(CRASHES_URL).mock(
            return_value=Response(200, json=[make_crash_record()])
        )

        with TrafficClient() as client:
            crashes: list[CrashRecord] = client.get_crashes(
                start=datetime(2026, 1, 1, tzinfo=CHICAGO),
                end=datetime(2026, 1, 2, tzinfo=CHICAGO),
            )

            assert crashes[0].crash_date.tzinfo == ZoneInfo("America/Chicago")
            assert crashes[0].date_police_notified.tzinfo == ZoneInfo("America/Chicago")


# __HISTORICAL_BOUNDARY must be pinned to a fixed America/Chicago zone
def test_boundary_routing_unaffected_by_host_timezone():
    with respx.mock:
        route = respx.get(HISTORICAL_2024_TO_NOW_URL).mock(
            return_value=Response(200, json=[])
        )

        with TrafficClient() as client:
            _ = client.get_historical_speeds(
                start=datetime(2024, 6, 12, tzinfo=ZoneInfo("America/Chicago")),
                end=datetime(2024, 6, 13, tzinfo=ZoneInfo("America/Chicago")),
            )

            assert route.called


# The query asks Socrata for its system "last revised" column alongside the normal columns
def test_crashes_request_selects_updated_at():
    with respx.mock:
        route = respx.get(CRASHES_URL).mock(return_value=Response(200, json=[]))

        with TrafficClient() as client:
            _ = client.get_crashes(
                start=datetime(2026, 1, 1, tzinfo=CHICAGO),
                end=datetime(2026, 1, 2, tzinfo=CHICAGO),
            )

            request: Request = cast(Request, route.calls[0].request)
            assert request.url.params["$select"] == "*,:updated_at"


# :updated_at is parsed as UTC
def test_crashes_updated_at_parsed_as_utc():
    with respx.mock:
        _ = respx.get(CRASHES_URL).mock(
            return_value=Response(
                200,
                json=[
                    make_crash_record(
                        extra_fields={":updated_at": "2026-05-21T00:01:36.369Z"}
                    )
                ],
            )
        )

        with TrafficClient() as client:
            crashes: list[CrashRecord] = client.get_crashes(
                start=datetime(2026, 1, 1, tzinfo=CHICAGO),
                end=datetime(2026, 1, 2, tzinfo=CHICAGO),
            )

            assert crashes[0].updated_at == datetime(
                2026, 5, 21, 0, 1, 36, 369000, tzinfo=UTC
            )


# A row without :updated_at still parses, with updated_at set to None
def test_crashes_updated_at_absent_is_none():
    with respx.mock:
        _ = respx.get(CRASHES_URL).mock(
            return_value=Response(200, json=[make_crash_record()])
        )

        with TrafficClient() as client:
            crashes: list[CrashRecord] = client.get_crashes(
                start=datetime(2026, 1, 1, tzinfo=CHICAGO),
                end=datetime(2026, 1, 2, tzinfo=CHICAGO),
            )

            assert len(crashes) == 1
            assert crashes[0].updated_at is None


# The system column is typed on the record, so it must not also appear in extra
def test_crashes_updated_at_excluded_from_extra():
    with respx.mock:
        _ = respx.get(CRASHES_URL).mock(
            return_value=Response(
                200,
                json=[
                    make_crash_record(
                        extra_fields={":updated_at": "2026-05-21T00:01:36.369Z"}
                    )
                ],
            )
        )

        with TrafficClient() as client:
            crashes: list[CrashRecord] = client.get_crashes(
                start=datetime(2026, 1, 1, tzinfo=CHICAGO),
                end=datetime(2026, 1, 2, tzinfo=CHICAGO),
            )

            assert ":updated_at" not in crashes[0].extra


# A malformed :updated_at is treated like any other malformed field: row skipped with a warning
def test_crashes_malformed_updated_at_skipped_with_warning():
    with respx.mock:
        _ = respx.get(CRASHES_URL).mock(
            return_value=Response(
                200,
                json=[
                    make_crash_record("good"),
                    make_crash_record(
                        "bad", extra_fields={":updated_at": "not-a-date"}
                    ),
                ],
            )
        )

        with TrafficClient() as client:
            with pytest.warns(RuntimeWarning):
                crashes: list[CrashRecord] = client.get_crashes(
                    start=datetime(2026, 1, 1, tzinfo=CHICAGO),
                    end=datetime(2026, 1, 2, tzinfo=CHICAGO),
                )

            assert [c.crash_record_id for c in crashes] == ["good"]
