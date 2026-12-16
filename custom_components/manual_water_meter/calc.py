"""Pure helpers that spread manual meter readings over hourly statistics.

This module has no Home Assistant imports so it can be unit tested on its own.
"""

from __future__ import annotations

from bisect import bisect_left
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
