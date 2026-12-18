"""Config and options flow for the Manual Water Meter integration."""

from __future__ import annotations

import secrets
from datetime import datetime, time
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigEntryState,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_NAME, UnitOfVolume
from homeassistant.core import callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.selector import (
    DateSelector,
    DateTimeSelector,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    TextSelector,
    TextSelectorConfig,
)
from homeassistant.util import dt as dt_util, slugify

from .calc import ImportLineError, parse_readings
from .const import (
    CONF_INITIAL_READING,
    CONF_INITIAL_READING_TIME,
    CONF_MONTHLY_FEE,
    CONF_PRICE,
    CONF_PRICES,
    CONF_READING,
    CONF_READINGS,
    CONF_STATISTIC_ID,
    CONF_TAKEN_AT,
    CONF_VALID_FROM,
    DOMAIN,
)
from .meter import WaterMeter, prices_from_options

READING_SELECTOR = NumberSelector(
    NumberSelectorConfig(
        min=0,
        step=0.001,
        mode=NumberSelectorMode.BOX,
        unit_of_measurement=UnitOfVolume.CUBIC_METERS,
    )
)

STEP_USER_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_NAME, default="Water meter"): TextSelector(),
        vol.Optional(CONF_INITIAL_READING): READING_SELECTOR,
    }
)


def make_statistic_id(name: str) -> str:
    """Build a stable, unique external statistic id for a new meter."""
    object_id = slugify(name) or "meter"
    return f"{DOMAIN}:{object_id}_{secrets.token_hex(3)}"


def _local(value: str | datetime) -> datetime:
    """Interpret a naive date/time from a form as local time."""
    when = dt_util.parse_datetime(value) if isinstance(value, str) else value
    if when is None:
        raise ValueError(value)
    if when.tzinfo is None:
        when = when.replace(tzinfo=dt_util.get_default_time_zone())
    return when


class ManualWaterMeterConfigFlow(ConfigFlow, domain=DOMAIN):
    """Add a manually read water meter."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Readings and prices are managed from the Configure button."""
        return ManualWaterMeterOptionsFlow()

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


class ManualWaterMeterOptionsFlow(OptionsFlow):
    """Menu to add readings, import readings, undo the last one and set prices."""

    @property
    def _meter(self) -> WaterMeter:
        return self.config_entry.runtime_data

    def _last_reading_text(self) -> str:
        last = self._meter.last_reading
        if last is None:
            return "–"
        when = dt_util.as_local(last.time).strftime("%Y-%m-%d %H:%M")
        return f"{last.value:g} m³ ({when})"

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the menu."""
        if self.config_entry.state is not ConfigEntryState.LOADED:
            return self.async_abort(reason="not_loaded")
        return self.async_show_menu(
            step_id="init",
            menu_options=["add_reading", "import_readings", "remove_last_reading", "price"],
            description_placeholders={"last": self._last_reading_text()},
        )

    async def async_step_add_reading(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """One reading with date and time."""
        errors: dict[str, str] = {}
        placeholders = {"last": self._last_reading_text()}
        if user_input is not None:
            try:
                await self._meter.async_add_reading(
                    user_input[CONF_READING], _local(user_input[CONF_TAKEN_AT])
                )
            except ServiceValidationError as err:
                errors["base"] = err.translation_key or "unknown"
                placeholders |= err.translation_placeholders or {}
            else:
                return self.async_abort(reason="reading_added")
        now = dt_util.now().replace(second=0, microsecond=0).strftime("%Y-%m-%d %H:%M:%S")
        schema = vol.Schema(
            {
                vol.Required(CONF_READING): READING_SELECTOR,
                vol.Required(CONF_TAKEN_AT, default=now): DateTimeSelector(),
            }
        )
        if user_input is not None:
            schema = self.add_suggested_values_to_schema(schema, user_input)
        elif (last := self._meter.last_reading) is not None:
            # Start from the last reading; usually only the last digits change.
            schema = self.add_suggested_values_to_schema(schema, {CONF_READING: last.value})
        return self.async_show_form(
            step_id="add_reading",
            data_schema=schema,
            errors=errors,
            description_placeholders=placeholders,
        )

    async def async_step_import_readings(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Several readings pasted as text, one per line."""
        errors: dict[str, str] = {}
        placeholders = {"line_no": "", "line": "", "count": "0"}
        if user_input is not None:
            try:
                parsed = parse_readings(user_input[CONF_READINGS])
                if not parsed:
                    errors["base"] = "import_empty"
                else:
                    await self._meter.async_add_readings(
                        [(_local(when), value) for when, value in parsed]
                    )
            except ImportLineError as err:
                errors["base"] = "import_line_invalid"
                placeholders |= {"line_no": str(err.line_no), "line": err.line}
            except ServiceValidationError as err:
                errors["base"] = err.translation_key or "unknown"
                placeholders |= err.translation_placeholders or {}
            if not errors:
                return self.async_abort(
                    reason="readings_imported",
                    description_placeholders={"count": str(len(parsed))},
                )
        schema = vol.Schema(
            {vol.Required(CONF_READINGS): TextSelector(TextSelectorConfig(multiline=True))}
        )
        if user_input is not None:
            schema = self.add_suggested_values_to_schema(schema, user_input)
        return self.async_show_form(
            step_id="import_readings",
            data_schema=schema,
            errors=errors,
            description_placeholders=placeholders,
        )

    async def async_step_remove_last_reading(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm, then remove the latest reading."""
        if self._meter.last_reading is None:
            return self.async_abort(reason="no_readings")
        if user_input is not None:
            await self._meter.async_remove_last_reading()
            return self.async_abort(reason="reading_removed")
        return self.async_show_form(
            step_id="remove_last_reading",
            data_schema=vol.Schema({}),
            description_placeholders={"last": self._last_reading_text()},
        )

    def _schedule_text(self) -> str:
        currency = self.hass.config.currency
        periods = prices_from_options(self.config_entry.options)
        if not periods:
            return "–"
        lines = []
        for p in periods:
            since = (
                dt_util.as_local(p.start).strftime("%Y-%m-%d") if p.start else "first reading"
            )
            lines.append(
                f"- {since}: {p.price:g} {currency}/m³ + {p.monthly_fee:g} {currency}/month"
            )
        return "\n".join(lines)

    async def async_step_price(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Set the price; without a date it applies to all readings."""
        currency = self.hass.config.currency
        errors: dict[str, str] = {}
        if user_input is not None:
            price = user_input.get(CONF_PRICE)
            fee = float(user_input.get(CONF_MONTHLY_FEE) or 0)
            valid_from = user_input.get(CONF_VALID_FROM)
            prices = list(self.config_entry.options.get(CONF_PRICES, []))
            if valid_from:
                if price is None:
                    errors[CONF_PRICE] = "price_required"
                else:
                    start = _local(datetime.combine(dt_util.parse_date(valid_from), time()))
                    start_iso = dt_util.as_utc(start).isoformat()
                    prices = [
                        p for p in prices if not p.get("start") or p["start"] < start_iso
                    ]
                    prices.append({"start": start_iso, "price": float(price), "monthly_fee": fee})
            elif price is None and not fee:
                prices = []  # cost tracking off
            else:
                prices = [{"start": None, "price": float(price or 0), "monthly_fee": fee}]
            if not errors:
                return self.async_create_entry(
                    data={**self.config_entry.options, CONF_PRICES: prices}
                )

        current = prices_from_options(self.config_entry.options)
        latest = current[-1] if current else None
        price_unit = f"{currency}/m³"
        schema = vol.Schema(
            {
                vol.Optional(CONF_PRICE): NumberSelector(
                    NumberSelectorConfig(
                        min=0, step="any", mode=NumberSelectorMode.BOX,
                        unit_of_measurement=price_unit,
                    )
                ),
                vol.Optional(CONF_MONTHLY_FEE): NumberSelector(
                    NumberSelectorConfig(
                        min=0, step=0.01, mode=NumberSelectorMode.BOX,
                        unit_of_measurement=f"{currency}/month",
                    )
                ),
                vol.Optional(CONF_VALID_FROM): DateSelector(),
            }
        )
        suggested = user_input or (
            {CONF_PRICE: latest.price, CONF_MONTHLY_FEE: latest.monthly_fee} if latest else {}
        )
        return self.async_show_form(
            step_id="price",
            data_schema=self.add_suggested_values_to_schema(schema, suggested),
            errors=errors,
            description_placeholders={
                "schedule": self._schedule_text(),
                "currency": currency,
                "name": self.config_entry.title,
            },
        )
