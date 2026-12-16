"""Config flow for the Manual Water Meter integration."""

from __future__ import annotations

import secrets
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_NAME, UnitOfVolume
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    TextSelector,
)
from homeassistant.util import dt as dt_util, slugify

from .const import CONF_INITIAL_READING, CONF_INITIAL_READING_TIME, CONF_STATISTIC_ID, DOMAIN

STEP_USER_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_NAME, default="Water meter"): TextSelector(),
        vol.Optional(CONF_INITIAL_READING): NumberSelector(
            NumberSelectorConfig(
                min=0,
                step=0.001,
                mode=NumberSelectorMode.BOX,
                unit_of_measurement=UnitOfVolume.CUBIC_METERS,
            )
        ),
    }
)


def make_statistic_id(name: str) -> str:
    """Build a stable, unique external statistic id for a new meter."""
    object_id = slugify(name) or "meter"
    return f"{DOMAIN}:{object_id}_{secrets.token_hex(3)}"


class ManualWaterMeterConfigFlow(ConfigFlow, domain=DOMAIN):
    """Add a manually read water meter."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for a name and an optional first reading."""
        if user_input is not None:
            name = user_input[CONF_NAME].strip() or "Water meter"
            data: dict[str, Any] = {CONF_STATISTIC_ID: make_statistic_id(name)}
            if (initial := user_input.get(CONF_INITIAL_READING)) is not None:
                data[CONF_INITIAL_READING] = float(initial)
                data[CONF_INITIAL_READING_TIME] = dt_util.utcnow().isoformat()
            return self.async_create_entry(title=name, data=data)

        return self.async_show_form(step_id="user", data_schema=STEP_USER_SCHEMA)
