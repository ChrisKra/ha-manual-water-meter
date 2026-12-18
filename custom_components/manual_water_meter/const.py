"""Constants for the Manual Water Meter integration."""

from __future__ import annotations

from typing import Final

DOMAIN: Final = "manual_water_meter"

CONF_STATISTIC_ID: Final = "statistic_id"
CONF_INITIAL_READING: Final = "initial_reading"
CONF_INITIAL_READING_TIME: Final = "initial_reading_time"

SERVICE_ADD_READING: Final = "add_reading"
SERVICE_REMOVE_LAST_READING: Final = "remove_last_reading"

ATTR_CONFIG_ENTRY_ID: Final = "config_entry_id"
ATTR_READING: Final = "reading"
ATTR_TIMESTAMP: Final = "timestamp"

STORAGE_VERSION: Final = 1

CONF_PRICES: Final = "prices"
CONF_PRICE: Final = "price"
CONF_MONTHLY_FEE: Final = "monthly_fee"
CONF_VALID_FROM: Final = "valid_from"
CONF_READING: Final = "reading"
CONF_TAKEN_AT: Final = "taken_at"
CONF_READINGS: Final = "readings"
