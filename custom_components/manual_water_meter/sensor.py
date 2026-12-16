"""Sensors showing the latest reading and recent usage."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfVolume
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .entity import WaterMeterEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Set up sensors."""
    async_add_entities(
        [
            LastReadingSensor(entry, "last_reading"),
            LastReadingTimeSensor(entry, "last_reading_time"),
            AverageDailyUsageSensor(entry, "average_daily_usage"),
        ]
    )


class LastReadingSensor(WaterMeterEntity, SensorEntity):
    """Latest meter reading.

    Deliberately has no state_class: the usage history lives in the backfilled
    external statistic, which is what the Energy dashboard should use.
    """

    _attr_device_class = SensorDeviceClass.WATER
    _attr_native_unit_of_measurement = UnitOfVolume.CUBIC_METERS
    _attr_suggested_display_precision = 3

    @property
    def native_value(self) -> float | None:
        last = self.meter.last_reading
        return last.value if last else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "statistic_id": self.meter.statistic_id,
            "reading_count": len(self.meter.readings),
        }


class LastReadingTimeSensor(WaterMeterEntity, SensorEntity):
    """When the latest reading was taken."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP

    @property
    def native_value(self) -> datetime | None:
        last = self.meter.last_reading
        return last.time if last else None


class AverageDailyUsageSensor(WaterMeterEntity, SensorEntity):
    """Average liters per day between the last two readings."""

    _attr_native_unit_of_measurement = "L/d"
    _attr_suggested_display_precision = 0

    @property
    def native_value(self) -> float | None:
        return self.meter.average_daily_usage
