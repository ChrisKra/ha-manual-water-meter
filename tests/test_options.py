"""Configure menu, costs and backward compatibility."""

from datetime import timedelta

import pytest
from freezegun.api import FrozenDateTimeFactory

from homeassistant.components.recorder import Recorder
from homeassistant.components.recorder.statistics import statistics_during_period
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)

from custom_components.manual_water_meter.const import CONF_STATISTIC_ID, DOMAIN

STAT_ID = f"{DOMAIN}:house_abc123"
COST_ID = f"{STAT_ID}_cost"
NOW = "2026-12-10T12:00:00+00:00"


@pytest.fixture(autouse=True)
def setup_env(recorder_mock: Recorder, enable_custom_integrations: None) -> None:
    """Start the recorder before hass, then allow custom integrations."""


@pytest.fixture
async def entry(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> MockConfigEntry:
    """A meter created before prices existed (no options at all)."""
    await hass.config.async_update(time_zone="UTC", currency="EUR")
    freezer.move_to(dt_util.parse_datetime(NOW))
    entry = MockConfigEntry(domain=DOMAIN, title="House", data={CONF_STATISTIC_ID: STAT_ID})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def _stats(hass: HomeAssistant, stat_id: str):
    await hass.async_block_till_done()
    await async_wait_recording_done(hass)
    start = dt_util.parse_datetime("2026-11-01T00:00:00+00:00")
    result = await hass.async_add_executor_job(
        statistics_during_period, hass, start, start + timedelta(days=60),
        {stat_id}, "hour", None, {"state", "sum"},
    )
    return result.get(stat_id, [])


async def _menu(hass: HomeAssistant, entry: MockConfigEntry, step: str):
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.MENU
    return await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": step}
    )


async def _import(hass, entry, text):
    result = await _menu(hass, entry, "import_readings")
    return await hass.config_entries.options.async_configure(result["flow_id"], {"readings": text})


async def _price(hass, entry, **data):
    result = await _menu(hass, entry, "price")
    result = await hass.config_entries.options.async_configure(result["flow_id"], data)
    await hass.async_block_till_done()
    return result


async def test_old_meter_without_prices_keeps_working(hass: HomeAssistant, entry) -> None:
    await hass.services.async_call(
        DOMAIN, "add_reading",
        {"config_entry_id": entry.entry_id, "reading": 10, "timestamp": "2026-12-08 12:00:00"},
        blocking=True,
    )
    await hass.services.async_call(
        DOMAIN, "add_reading", {"config_entry_id": entry.entry_id, "reading": 12}, blocking=True
    )
    assert len(await _stats(hass, STAT_ID)) == 49
    assert await _stats(hass, COST_ID) == []


async def test_add_reading_from_menu(hass: HomeAssistant, entry) -> None:
    result = await _menu(hass, entry, "add_reading")
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"reading": 5.5, "taken_at": "2026-12-09 08:30:00"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reading_added"
    reading = entry.runtime_data.last_reading
    assert reading.value == 5.5
    assert reading.time == dt_util.parse_datetime("2026-12-09T08:30:00+00:00")


async def test_import_is_atomic_and_reports_errors(hass: HomeAssistant, entry) -> None:
    result = await _import(hass, entry, "2026-12-01; 1\n2026-12-0x; 2")
    assert result["errors"] == {"base": "import_line_invalid"}
    result = await _import(hass, entry, "2026-12-01; 5\n2026-12-03; 4")
    assert result["errors"] == {"base": "lower_than_previous"}
    assert entry.runtime_data.readings == []

    result = await _import(hass, entry, "2026-12-05 00:00; 3\n01.12.2026; 1\n2026-12-03;2")
    assert result["reason"] == "readings_imported"
    assert [r.value for r in entry.runtime_data.readings] == [1, 2, 3]
    rows = await _stats(hass, STAT_ID)
    assert rows[-1]["sum"] == pytest.approx(2.0)


async def test_price_applies_to_past_readings(hass: HomeAssistant, entry) -> None:
    await _import(hass, entry, "2026-12-01; 100\n2026-12-03; 104.8")  # 0.1 m³/h
    result = await _price(hass, entry, price=2.5)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    costs = await _stats(hass, COST_ID)
    assert len(costs) == 49
    assert costs[0]["sum"] == pytest.approx(0.25)
    assert costs[-1]["sum"] == pytest.approx(4.8 * 2.5)

    # New readings keep extending the cost history.
    await hass.services.async_call(
        DOMAIN, "add_reading",
        {"config_entry_id": entry.entry_id, "reading": 106, "timestamp": "2026-12-04 00:00:00"},
        blocking=True,
    )
    costs = await _stats(hass, COST_ID)
    assert costs[-1]["sum"] == pytest.approx(6.0 * 2.5)

    # Survives a restart without recalculating.
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.runtime_data.prices[0].price == 2.5


async def test_price_change_from_date_keeps_older_costs(hass: HomeAssistant, entry) -> None:
    await _import(hass, entry, "2026-12-01; 0\n2026-12-03; 48")  # 1 m³/h
    await _price(hass, entry, price=1.0)
    await _price(hass, entry, price=3.0, valid_from="2026-12-02")
    costs = await _stats(hass, COST_ID)
    assert costs[23]["sum"] == pytest.approx(24.0)  # day one at 1 €/m³
    assert costs[47]["sum"] == pytest.approx(24.0 + 24 * 3.0)

    # Without a date the new price replaces the whole history.
    await _price(hass, entry, price=2.0)
    costs = await _stats(hass, COST_ID)
    assert costs[47]["sum"] == pytest.approx(48 * 2.0)
    assert len(entry.options["prices"]) == 1


async def test_monthly_fee_and_turning_costs_off(hass: HomeAssistant, entry) -> None:
    await _import(hass, entry, "2026-11-01; 0\n2026-12-01; 0")
    await _price(hass, entry, price=0, monthly_fee=30)
    costs = await _stats(hass, COST_ID)
    # November fully covered: 30 € spread over its hours (+ the hour holding the last reading)
    assert costs[-2]["sum"] == pytest.approx(30.0, abs=0.05)

    result = await _menu(hass, entry, "price")
    result = await hass.config_entries.options.async_configure(result["flow_id"], {})
    await hass.async_block_till_done()
    assert entry.options["prices"] == []
    assert await _stats(hass, COST_ID) == []


async def test_valid_from_needs_a_price(hass: HomeAssistant, entry) -> None:
    result = await _price(hass, entry, valid_from="2026-12-02")
    assert result["errors"] == {"price": "price_required"}


async def test_remove_last_reading_from_menu(hass: HomeAssistant, entry) -> None:
    await _import(hass, entry, "2026-12-01; 1\n2026-12-02; 2")
    result = await _menu(hass, entry, "remove_last_reading")
    result = await hass.config_entries.options.async_configure(result["flow_id"], {})
    assert result["reason"] == "reading_removed"
    assert [r.value for r in entry.runtime_data.readings] == [1]
