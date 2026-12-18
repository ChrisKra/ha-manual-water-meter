"""Pure helpers that spread manual meter readings over hourly statistics.

This module has no Home Assistant imports so it can be unit tested on its own.
"""

from __future__ import annotations

from bisect import bisect_left
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

HOUR = timedelta(hours=1)


@dataclass(frozen=True, order=True)
class Reading:
    """A single meter reading. ``time`` must be timezone aware (UTC)."""

    time: datetime
    value: float


class ReadingError(ValueError):
    """A new reading does not fit between its neighbours."""

    def __init__(self, key: str, conflicting: Reading) -> None:
        super().__init__(key)
        self.key = key
        self.conflicting = conflicting


def floor_hour(when: datetime) -> datetime:
    """Return the start of the hour containing ``when``."""
    return when.replace(minute=0, second=0, microsecond=0)


def insert_reading(
    readings: list[Reading], new: Reading
) -> tuple[list[Reading], datetime | None]:
    """Insert ``new`` into the sorted ``readings``.

    A reading with the same timestamp is replaced. Raises ``ReadingError`` if the
    meter would run backwards. Returns the new list and the time from which hourly
    statistics must be recomputed (``None`` means: everything).
    """
    result = [r for r in readings if r.time != new.time]
    idx = bisect_left([r.time for r in result], new.time)
    if idx > 0 and new.value < result[idx - 1].value:
        raise ReadingError("lower_than_previous", result[idx - 1])
    if idx < len(result) and new.value > result[idx].value:
        raise ReadingError("higher_than_next", result[idx])
    result.insert(idx, new)
    # Inserting a new first reading changes the baseline of every sum.
    since = None if idx == 0 else result[idx - 1].time
    return result, since


def hourly_rows(
    readings: list[Reading], since: datetime | None = None
) -> list[tuple[datetime, float, float]]:
    """Build hourly ``(start, state, sum)`` rows from sorted readings.

    Rows run from the hour containing ``since`` (default: the first reading)
    through the hour containing the last reading. ``state`` is the meter value at
    the end of the hour, linearly interpolated between readings, so the usage
    between two readings is spread evenly over time. After the last reading the
    value is held flat until the next reading arrives. ``sum`` is ``state`` minus
    the first reading, i.e. total usage since tracking began.
    """
    if not readings:
        return []

    base = readings[0].value
    first_hour = floor_hour(readings[0].time)
    hour = first_hour if since is None else max(first_hour, floor_hour(since))
    last_hour = floor_hour(readings[-1].time)
    last_idx = len(readings) - 1

    rows: list[tuple[datetime, float, float]] = []
    i = 0
    while hour <= last_hour:
        end = hour + HOUR
        # Advance to the last reading taken at or before the end of this hour.
        while i < last_idx and readings[i + 1].time <= end:
            i += 1
        current = readings[i]
        if i == last_idx:
            value = current.value
        else:
            nxt = readings[i + 1]
            fraction = (end - current.time) / (nxt.time - current.time)
            value = current.value + (nxt.value - current.value) * fraction
        value = round(value, 6)
        rows.append((hour, value, round(value - base, 6)))
        hour = end
    return rows


# --------------------------------------------------------------------- costs


@dataclass(frozen=True)
class PricePeriod:
    """A price valid from ``start`` (``None``: from the very first reading)."""

    start: datetime | None
    price: float  # per m³
    monthly_fee: float = 0.0


def price_at(periods: list[PricePeriod], when: datetime) -> PricePeriod | None:
    """Return the period that applies at ``when``, if any."""
    current = None
    for period in sorted(periods, key=lambda p: (p.start is not None, p.start)):
        if period.start is None or period.start <= when:
            current = period
    return current


def cost_rows(
    rows: list[tuple[datetime, float, float]],
    rate: Callable[[datetime], tuple[float, float]],
) -> list[tuple[datetime, float, float]]:
    """Turn hourly usage rows into hourly cost rows.

    ``rows`` must be the full output of ``hourly_rows`` (starting at the first
    reading). ``rate(hour_start)`` returns ``(price_per_m3, fee_for_this_hour)``.
    Returns ``(start, state, sum)`` with state = sum = cumulative cost.
    """
    out: list[tuple[datetime, float, float]] = []
    prev_usage = 0.0
    total = 0.0
    for start, _state, usage_sum in rows:
        price, fee = rate(start)
        total += (usage_sum - prev_usage) * price + fee
        prev_usage = usage_sum
        rounded = round(total, 4)
        out.append((start, rounded, rounded))
    return out


# ------------------------------------------------------------- bulk import

_DATE_FORMATS = (
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%dT%H:%M",
    "%Y-%m-%d",
    "%d.%m.%Y %H:%M:%S",
    "%d.%m.%Y %H:%M",
    "%d.%m.%Y",
)


class ImportLineError(ValueError):
    """A pasted line could not be understood."""

    def __init__(self, line_no: int, line: str) -> None:
        super().__init__(f"line {line_no}: {line}")
        self.line_no = line_no
        self.line = line


def _parse_date(text: str) -> datetime | None:
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def _parse_value(text: str) -> float | None:
    text = text.strip().lower().removesuffix("m³").removesuffix("m3").strip()
    if "," in text and "." not in text:
        text = text.replace(",", ".")
    try:
        value = float(text)
    except ValueError:
        return None
    return value if value >= 0 else None


def parse_readings(text: str) -> list[tuple[datetime, float]]:
    """Parse pasted lines of ``<date[ time]><separator><reading>``.

    Separators: semicolon, tab, comma or spaces. Dates as 2026-11-30 08:00 or
    30.11.2026 08:00; a missing time means midnight. Decimal commas are fine.
    Empty lines, ``#`` comments and lines without digits (headers) are skipped.
    Returned datetimes are naive (local time).
    """
    result: list[tuple[datetime, float]] = []
    for line_no, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#") or not any(c.isdigit() for c in line):
            continue
        parsed = None
        for sep in (";", "\t", ","):
            if sep in line:
                date_part, _, value_part = line.rpartition(sep)
                when, value = _parse_date(date_part.strip()), _parse_value(value_part)
                if when is not None and value is not None:
                    parsed = (when, value)
                    break
        if parsed is None and " " in line:
            date_part, _, value_part = line.rpartition(" ")
            when, value = _parse_date(date_part.strip()), _parse_value(value_part)
            if when is not None and value is not None:
                parsed = (when, value)
        if parsed is None:
            raise ImportLineError(line_no, line)
        result.append(parsed)
    return result
