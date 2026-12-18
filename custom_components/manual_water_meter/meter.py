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

from .calc import (
    PricePeriod,
    Reading,
    ReadingError,
    cost_rows,
    floor_hour,
    hourly_rows,
    insert_reading,
    price_at,
)
from .const import CONF_PRICES, CONF_STATISTIC_ID, DOMAIN, STORAGE_VERSION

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


def prices_from_options(options: dict[str, Any]) -> list[PricePeriod]:
    """Read the price schedule stored in a config entry's options."""
    periods = []
    for raw in options.get(CONF_PRICES, []):
        start = dt_util.parse_datetime(raw["start"]) if raw.get("start") else None
        periods.append(
            PricePeriod(
                start=dt_util.as_utc(start) if start else None,
                price=float(raw.get("price", 0)),
                monthly_fee=float(raw.get("monthly_fee", 0)),
            )
        )
    return sorted(periods, key=lambda p: (p.start is not None, p.start))


def _reading_error(err: ReadingError, value: float) -> ServiceValidationError:
    return ServiceValidationError(
        translation_domain=DOMAIN,
        translation_key=err.key,
        translation_placeholders={
            "value": f"{float(value):g}",
            "other_value": f"{err.conflicting.value:g}",
            "other_time": dt_util.as_local(err.conflicting.time).strftime("%Y-%m-%d %H:%M"),
        },
    )


class WaterMeter:
    """Holds readings and keeps the external statistics in sync with them."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self.statistic_id: str = entry.data[CONF_STATISTIC_ID]
        self.cost_statistic_id = f"{self.statistic_id}_cost"
        self.prices: list[PricePeriod] = prices_from_options(entry.options)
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

    @staticmethod
    def _normalize(when: datetime | None) -> datetime:
        now = dt_util.utcnow()
        when = now if when is None else dt_util.as_utc(when)
        if when > now + FUTURE_TOLERANCE:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="future_timestamp"
            )
        # Statistics have second resolution at best; drop microseconds.
        return when.replace(microsecond=0)

    async def async_add_reading(self, value: float, when: datetime | None = None) -> None:
        """Add (or replace) a reading and backfill the statistics."""
        await self.async_add_readings([(when, value)])

    async def async_add_readings(
        self, entries: list[tuple[datetime | None, float]]
    ) -> None:
        """Add several readings at once. Nothing is saved if one does not fit."""
        normalized = sorted(
            (Reading(self._normalize(when), float(value)) for when, value in entries)
        )
        async with self._lock:
            readings = self.readings
            earliest: datetime | None = None
            rebuild_all = False
            for new in normalized:
                try:
                    readings, since = insert_reading(readings, new)
                except ReadingError as err:
                    raise _reading_error(err, new.value) from err
                if since is None:
                    rebuild_all = True
                elif earliest is None or since < earliest:
                    earliest = since
            self.readings = readings
            await self._async_save()
            self._sync(None if rebuild_all else earliest)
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
            # re-import. The recorder runs these tasks in order.
            self._rebuild(usage=True, costs=True)
        self._notify()

    async def async_set_prices(self, options: dict[str, Any]) -> None:
        """Apply a changed price schedule to the whole cost history."""
        prices = prices_from_options(options)
        if prices == self.prices:
            return
        async with self._lock:
            self.prices = prices
            self._rebuild(usage=False, costs=True)
        self._notify()

    # ------------------------------------------------------------- statistics

    def _rate(self, hour: datetime) -> tuple[float, float]:
        """Price per m³ and the share of the monthly fee for one hour."""
        period = price_at(self.prices, hour)
        if period is None:
            return 0.0, 0.0
        fee = 0.0
        if period.monthly_fee:
            local = dt_util.as_local(hour)
            month_start = local.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
            next_month = (month_start + timedelta(days=32)).replace(day=1)
            hours = (dt_util.as_utc(next_month) - dt_util.as_utc(month_start)).total_seconds() / 3600
            fee = period.monthly_fee / hours
        return period.price, fee

    @callback
    def _sync(self, since: datetime | None) -> None:
        """Write usage and cost rows from the hour containing ``since`` on."""
        self._import(self._metadata(), hourly_rows(self.readings, since))
        if self.prices:
            rows = cost_rows(hourly_rows(self.readings), self._rate)
            if since is not None:
                start = floor_hour(since)
                rows = [row for row in rows if row[0] >= start]
            self._import(self._cost_metadata(), rows)

    @callback
    def _rebuild(self, *, usage: bool, costs: bool) -> None:
        ids = ([self.statistic_id] if usage else []) + ([self.cost_statistic_id] if costs else [])
        get_instance(self.hass).async_clear_statistics(ids)
        if usage:
            self._import(self._metadata(), hourly_rows(self.readings))
        if costs and self.prices:
            self._import(self._cost_metadata(), cost_rows(hourly_rows(self.readings), self._rate))

    def _base_metadata(self) -> dict[str, Any]:
        meta: dict[str, Any] = {"source": DOMAIN, "has_sum": True}
        if StatisticMeanType is not None:
            meta["mean_type"] = StatisticMeanType.NONE
        else:
            meta["has_mean"] = False
        return meta

    @staticmethod
    def _has_unit_class() -> bool:
        return "unit_class" in getattr(StatisticMetaData, "__annotations__", {})

    def _metadata(self) -> StatisticMetaData:
        meta = self._base_metadata() | {
            "statistic_id": self.statistic_id,
            "name": self.entry.title,
            "unit_of_measurement": UnitOfVolume.CUBIC_METERS,
        }
        if VolumeConverter is not None and self._has_unit_class():
            meta["unit_class"] = VolumeConverter.UNIT_CLASS
        return meta  # type: ignore[return-value]

    def _cost_metadata(self) -> StatisticMetaData:
        meta = self._base_metadata() | {
            "statistic_id": self.cost_statistic_id,
            "name": f"{self.entry.title} cost",
            "unit_of_measurement": self.hass.config.currency,
        }
        if self._has_unit_class():
            meta["unit_class"] = None
        return meta  # type: ignore[return-value]

    @callback
    def _import(
        self, metadata: StatisticMetaData, rows: list[tuple[datetime, float, float]]
    ) -> None:
        if not rows:
            return
        stats = [
            StatisticData(start=start, state=state, sum=total)
            for start, state, total in rows
        ]
        async_add_external_statistics(self.hass, metadata, stats)
