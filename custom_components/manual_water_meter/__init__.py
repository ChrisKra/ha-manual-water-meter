"""Manual Water Meter: track water use from manually entered meter readings."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.storage import Store
from homeassistant.helpers.typing import ConfigType
from homeassistant.util import dt as dt_util

from .const import CONF_INITIAL_READING, CONF_INITIAL_READING_TIME, DOMAIN, STORAGE_VERSION
from .meter import WaterMeter, storage_key
from .services import async_setup_services

PLATFORMS: list[Platform] = [Platform.NUMBER, Platform.SENSOR]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

type ManualWaterMeterConfigEntry = ConfigEntry[WaterMeter]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the integration's actions."""
    async_setup_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ManualWaterMeterConfigEntry) -> bool:
    """Set up a water meter from a config entry."""
    meter = WaterMeter(hass, entry)
    await meter.async_load()

    # The setup dialog may carry a first reading; record it once, then forget it.
    if CONF_INITIAL_READING in entry.data:
        data = dict(entry.data)
        initial = data.pop(CONF_INITIAL_READING)
        when = dt_util.parse_datetime(data.pop(CONF_INITIAL_READING_TIME, "") or "")
        if not meter.readings:
            await meter.async_add_reading(initial, when)
        hass.config_entries.async_update_entry(entry, data=data)

    entry.runtime_data = meter
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def _async_options_updated(
    hass: HomeAssistant, entry: ManualWaterMeterConfigEntry
) -> None:
    """Recalculate the cost history when the price schedule changes."""
    await entry.runtime_data.async_set_prices(dict(entry.options))


async def async_unload_entry(hass: HomeAssistant, entry: ManualWaterMeterConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Delete stored readings. Imported statistics are kept as history."""
    await Store(hass, STORAGE_VERSION, storage_key(entry.entry_id)).async_remove()
