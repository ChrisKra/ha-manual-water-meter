"""Tests for the pure distribution logic."""

from datetime import UTC, datetime, timedelta

import pytest

from custom_components.manual_water_meter.calc import (
    Reading,
    ReadingError,
    hourly_rows,
    insert_reading,
)


def t(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, day, hour, minute, tzinfo=UTC)


def test_single_reading_gives_one_flat_row():
    rows = hourly_rows([Reading(t(1, 8, 30), 100.0)])
    assert rows == [(t(1, 8), 100.0, 0.0)]


def test_usage_spread_evenly_per_hour():
    readings = [Reading(t(1, 0), 100.0), Reading(t(3, 0), 104.8)]  # 4.8 m³ over 48 h
    rows = hourly_rows(readings)
    assert len(rows) == 49  # 48 full hours + the hour holding the last reading
    deltas = [round(b[2] - a[2], 6) for a, b in zip(rows, rows[1:])]
    assert all(d == pytest.approx(0.1) for d in deltas[:47])
    assert rows[23][1] == pytest.approx(102.4)  # end of day one: half the usage
    assert rows[-1] == (t(3, 0), 104.8, pytest.approx(4.8))


def test_partial_hours_get_proportional_share():
    readings = [Reading(t(1, 10, 30), 0.0), Reading(t(1, 12, 30), 2.0)]
    rows = hourly_rows(readings)
    assert [r[0] for r in rows] == [t(1, 10), t(1, 11), t(1, 12)]
    assert [r[1] for r in rows] == pytest.approx([0.5, 1.5, 2.0])


def test_daily_totals_match_readings():
    readings = [Reading(t(1, 18), 10.0), Reading(t(4, 6), 13.0)]  # 60 h, 0.05 m³/h
    rows = hourly_rows(readings)
    by_day: dict[int, float] = {}
    prev = 0.0
    for start, _state, total in rows:
        by_day[start.day] = by_day.get(start.day, 0) + total - prev
        prev = total
    assert by_day[1] == pytest.approx(0.3)  # 18:00–24:00
    assert by_day[2] == pytest.approx(1.2)
    assert by_day[3] == pytest.approx(1.2)
    assert by_day[4] == pytest.approx(0.3)


def test_since_limits_rows_and_keeps_baseline():
    readings = [Reading(t(1, 0), 50.0), Reading(t(2, 0), 51.0), Reading(t(3, 0), 53.0)]
    rows = hourly_rows(readings, since=t(2, 0))
    assert rows[0][0] == t(2, 0)
    assert rows[-1] == (t(3, 0), 53.0, 3.0)
    full = hourly_rows(readings)
    assert rows == full[-len(rows):]


def test_insert_appends_and_reports_previous_time():
    readings = [Reading(t(1, 0), 1.0)]
    result, since = insert_reading(readings, Reading(t(2, 0), 2.0))
    assert [r.value for r in result] == [1.0, 2.0]
    assert since == t(1, 0)


def test_insert_before_first_rebuilds_everything():
    _result, since = insert_reading([Reading(t(2, 0), 2.0)], Reading(t(1, 0), 1.0))
    assert since is None


def test_insert_same_time_replaces():
    readings = [Reading(t(1, 0), 1.0), Reading(t(2, 0), 2.0)]
    result, _ = insert_reading(readings, Reading(t(2, 0), 2.5))
    assert [r.value for r in result] == [1.0, 2.5]


def test_insert_rejects_meter_running_backwards():
    readings = [Reading(t(1, 0), 5.0), Reading(t(3, 0), 9.0)]
    with pytest.raises(ReadingError) as err:
        insert_reading(readings, Reading(t(4, 0), 4.0))
    assert err.value.key == "lower_than_previous"
    with pytest.raises(ReadingError) as err:
        insert_reading(readings, Reading(t(2, 0), 9.5))
    assert err.value.key == "higher_than_next"


def test_long_gap_is_cheap():
    readings = [Reading(t(1, 0) - timedelta(days=730), 0.0), Reading(t(1, 0), 200.0)]
    rows = hourly_rows(readings)
    assert len(rows) == 730 * 24 + 1
    assert rows[-1][2] == 200.0


# ------------------------------------------------------------------ costs

from custom_components.manual_water_meter.calc import (  # noqa: E402
    ImportLineError,
    PricePeriod,
    cost_rows,
    parse_readings,
    price_at,
)


def test_price_at_picks_latest_started_period():
    periods = [PricePeriod(None, 2.0), PricePeriod(t(10, 0), 3.0)]
    assert price_at(periods, t(5, 0)).price == 2.0
    assert price_at(periods, t(10, 0)).price == 3.0
    assert price_at([PricePeriod(t(10, 0), 3.0)], t(5, 0)) is None


def test_cost_rows_multiply_usage_and_add_fee():
    rows = hourly_rows([Reading(t(1, 0), 100.0), Reading(t(1, 10), 101.0)])  # 0.1 m³/h
    costs = cost_rows(rows, lambda hour: (4.0, 0.5))
    assert len(costs) == len(rows)
    assert costs[0][2] == pytest.approx(0.1 * 4 + 0.5)
    assert costs[-1][2] == pytest.approx(1.0 * 4 + 0.5 * 11)
    assert all(state == total for _, state, total in costs)


def test_cost_rows_follow_price_changes():
    rows = hourly_rows([Reading(t(1, 0), 0.0), Reading(t(1, 4), 4.0)])  # 1 m³/h
    costs = cost_rows(rows, lambda hour: (1.0 if hour < t(1, 2) else 10.0, 0.0))
    deltas = [round(b[2] - a[2], 6) for a, b in zip([(None, 0, 0)] + costs, costs)]
    assert deltas == [1.0, 1.0, 10.0, 10.0, 0.0]


def test_parse_readings_formats():
    text = """
    Datum;Zählerstand
    # notebook
    2026-11-30 08:00; 1196.20
    07.12.2026 09:30;1199,88
    2026-12-10\t1201.61 m³
    2026-12-12 07:15 1202.5
    """
    parsed = parse_readings(text)
    assert [v for _, v in parsed] == [1196.20, 1199.88, 1201.61, 1202.5]
    assert parsed[1][0] == datetime(2026, 12, 7, 9, 30)
    assert parsed[2][0] == datetime(2026, 12, 10, 0, 0)


def test_parse_readings_reports_bad_line():
    with pytest.raises(ImportLineError) as err:
        parse_readings("2026-11-30 08:00; 1196.2\n2026-13-01; 12\n")
    assert err.value.line_no == 2
