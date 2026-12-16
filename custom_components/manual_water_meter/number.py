"""Number entity for entering a new meter reading from the dashboard."""

from __future__ import annotations

from homeassistant.components.number import NumberDeviceClass, NumberEntity, NumberMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfVolume
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .entity import WaterMeterEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Set up the reading input."""
    async_add_entities([ReadingInput(entry, "reading_input")])


class ReadingInput(WaterMeterEntity, NumberEntity):
    """Setting this records a reading taken right now."""

    _attr_device_class = NumberDeviceClass.WATER
    _attr_native_unit_of_measurement = UnitOfVolume.CUBIC_METERS
    _attr_native_min_value = 0
    _attr_native_max_value = 9_999_999
    _attr_native_step = 0.001
    _attr_mode = NumberMode.BOX

    @property
    def native_value(self) -> float | None:
        """Show the latest reading."""
        last = self.meter.last_reading
        return last.value if last else None

    async def async_set_native_value(self, value: float) -> None:
        """Record a new reading."""
        await self.meter.async_add_reading(value)
