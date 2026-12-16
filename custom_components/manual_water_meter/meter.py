"""Runtime state of one manually read water meter."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.models import StatisticData, StatisticMetaData
from homeassistant.components.recorder.statistics import async_add_external_statistics
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfVolume
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .calc import Reading, ReadingError, hourly_rows, insert_reading
from .const import CONF_STATISTIC_ID, DOMAIN, STORAGE_VERSION

try:  # Home Assistant 2025.4+
    from homeassistant.components.recorder.models import StatisticMeanType
except ImportError:  # pragma: no cover - older releases
    StatisticMeanType = None  # type: ignore[assignment,misc]

try:
    from homeassistant.util.unit_conversion import VolumeConverter
except ImportError:  # pragma: no cover
    VolumeConverter = None  # type: ignore[assignment,misc]

FUTURE_TOLERANCE = timedelta(minutes=5)


def storage_key(entry_id: str) -> str:
    """Return the storage key holding the readings of a config entry."""
    return f"{DOMAIN}.{entry_id}"


class WaterMeter:
    """Holds readings and keeps the external statistic in sync with them."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self.statistic_id: str = entry.data[CONF_STATISTIC_ID]
        self.readings: list[Reading] = []
        self._store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, storage_key(entry.entry_id)
        )
        self._listeners: list[Callable[[], None]] = []
        self._lock = asyncio.Lock()

    # ------------------------------------------------------------------ state

    @property
    def last_reading(self) -> Reading | None:
        """Most recent reading."""
        return self.readings[-1] if self.readings else None

    @property
    def average_daily_usage(self) -> float | None:
        """Average usage in liters per day between the last two readings."""
        if len(self.readings) < 2:
            return None
        prev, last = self.readings[-2], self.readings[-1]
        days = (last.time - prev.time).total_seconds() / 86400
        if days <= 0:
            return None
        return (last.value - prev.value) * 1000 / days

    @callback
    def async_add_listener(self, update: Callable[[], None]) -> Callable[[], None]:
        """Register a callback for when readings change."""
        self._listeners.append(update)

        @callback
        def remove() -> None:
            self._listeners.remove(update)

        return remove

    @callback
    def _notify(self) -> None:
        for update in list(self._listeners):
            update()

    # ---------------------------------------------------------------- storage

    async def async_load(self) -> None:
        """Load readings from storage."""
        data = await self._store.async_load() or {}
        readings = []
        for raw in data.get("readings", []):
            when = dt_util.parse_datetime(raw["time"])
            if when is None:
                continue
            readings.append(Reading(dt_util.as_utc(when), float(raw["value"])))
        self.readings = sorted(readings)

    async def _async_save(self) -> None:
        await self._store.async_save(
            {
                "readings": [
                    {"time": r.time.isoformat(), "value": r.value}
                    for r in self.readings
                ]
            }
        )

    # ---------------------------------------------------------------- actions

    async def async_add_reading(self, value: float, when: datetime | None = None) -> None:
        """Add (or replace) a reading and backfill the statistics."""
        now = dt_util.utcnow()
        when = now if when is None else dt_util.as_utc(when)
        if when > now + FUTURE_TOLERANCE:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="future_timestamp"
            )
        # Statistics have second resolution at best; drop microseconds.
        when = when.replace(microsecond=0)

        async with self._lock:
            try:
                readings, since = insert_reading(self.readings, Reading(when, float(value)))
            except ReadingError as err:
                raise ServiceValidationError(
                    translation_domain=DOMAIN,
                    translation_key=err.key,
                    translation_placeholders={
                        "value": f"{float(value):g}",
                        "other_value": f"{err.conflicting.value:g}",
                        "other_time": dt_util.as_local(err.conflicting.time).strftime(
                            "%Y-%m-%d %H:%M"
                        ),
                    },
                ) from err
            self.readings = readings
            await self._async_save()
            self._import(hourly_rows(self.readings, since))
        self._notify()

    async def async_remove_last_reading(self) -> None:
        """Remove the latest reading and rebuild the statistics from scratch."""
        async with self._lock:
            if not self.readings:
                raise ServiceValidationError(
                    translation_domain=DOMAIN, translation_key="no_readings"
                )
            self.readings = self.readings[:-1]
            await self._async_save()
            # Rows after the new last reading would otherwise linger, so wipe and
            # re-import. The recorder runs both tasks in order.
            get_instance(self.hass).async_clear_statistics([self.statistic_id])
            self._import(hourly_rows(self.readings))
        self._notify()

    # ------------------------------------------------------------- statistics

    def _metadata(self) -> StatisticMetaData:
        meta: dict[str, Any] = {
            "source": DOMAIN,
            "statistic_id": self.statistic_id,
            "name": self.entry.title,
            "unit_of_measurement": UnitOfVolume.CUBIC_METERS,
            "has_sum": True,
        }
        if StatisticMeanType is not None:
            meta["mean_type"] = StatisticMeanType.NONE
        else:
            meta["has_mean"] = False
        if VolumeConverter is not None and "unit_class" in getattr(
            StatisticMetaData, "__annotations__", {}
        ):
            meta["unit_class"] = VolumeConverter.UNIT_CLASS
        return meta  # type: ignore[return-value]

    @callback
    def _import(self, rows: list[tuple[datetime, float, float]]) -> None:
        if not rows:
            return
        stats = [
            StatisticData(start=start, state=state, sum=total)
            for start, state, total in rows
        ]
        async_add_external_statistics(self.hass, self._metadata(), stats)
