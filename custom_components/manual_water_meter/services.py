"""Actions of the Manual Water Meter integration."""

from __future__ import annotations

import voluptuous as vol

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.util import dt as dt_util

from .const import (
    ATTR_CONFIG_ENTRY_ID,
    ATTR_READING,
    ATTR_TIMESTAMP,
    DOMAIN,
    SERVICE_ADD_READING,
    SERVICE_REMOVE_LAST_READING,
)
from .meter import WaterMeter

ENTRY_SCHEMA = vol.Schema({vol.Required(ATTR_CONFIG_ENTRY_ID): cv.string})
ADD_READING_SCHEMA = ENTRY_SCHEMA.extend(
    {
        vol.Required(ATTR_READING): vol.All(vol.Coerce(float), vol.Range(min=0)),
        vol.Optional(ATTR_TIMESTAMP): cv.datetime,
    }
)


def _get_meter(hass: HomeAssistant, call: ServiceCall) -> WaterMeter:
    entry_id = call.data[ATTR_CONFIG_ENTRY_ID]
    entry = hass.config_entries.async_get_entry(entry_id)
    if entry is None or entry.domain != DOMAIN:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="entry_not_found",
            translation_placeholders={"entry_id": entry_id},
        )
    if entry.state is not ConfigEntryState.LOADED:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="entry_not_loaded",
            translation_placeholders={"title": entry.title},
        )
    return entry.runtime_data


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register actions."""

    async def add_reading(call: ServiceCall) -> None:
        when = call.data.get(ATTR_TIMESTAMP)
        if when is not None and when.tzinfo is None:
            # The UI date picker sends local time without an offset.
            when = when.replace(tzinfo=dt_util.get_default_time_zone())
        await _get_meter(hass, call).async_add_reading(call.data[ATTR_READING], when)

    async def remove_last_reading(call: ServiceCall) -> None:
        await _get_meter(hass, call).async_remove_last_reading()

    hass.services.async_register(
        DOMAIN, SERVICE_ADD_READING, add_reading, schema=ADD_READING_SCHEMA
    )
    hass.services.async_register(
        DOMAIN, SERVICE_REMOVE_LAST_READING, remove_last_reading, schema=ENTRY_SCHEMA
    )
