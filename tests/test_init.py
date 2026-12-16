"""End-to-end tests against a real recorder."""

from datetime import timedelta

import pytest
from freezegun.api import FrozenDateTimeFactory

from homeassistant.components.recorder import Recorder
from homeassistant.components.recorder.statistics import statistics_during_period
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)

from custom_components.manual_water_meter.const import CONF_STATISTIC_ID, DOMAIN

STAT_ID = f"{DOMAIN}:house_abc123"


@pytest.fixture(autouse=True)
def setup_env(recorder_mock: Recorder, enable_custom_integrations: None) -> None:
    """Start the recorder before hass, then allow custom integrations."""


async def _setup(hass: HomeAssistant) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, title="House", data={CONF_STATISTIC_ID: STAT_ID})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def _stats(hass: HomeAssistant, start, end):
    await async_wait_recording_done(hass)
    result = await hass.async_add_executor_job(
        statistics_during_period, hass, start, end, {STAT_ID}, "hour", None, {"state", "sum"}
    )
    return result.get(STAT_ID, [])


async def test_readings_are_backfilled(
    recorder_mock: Recorder, hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    start = dt_util.parse_datetime("2026-12-01T00:00:00+00:00")
    freezer.move_to(start)
    entry = await _setup(hass)

    await hass.services.async_call(
        DOMAIN, "add_reading",
        {"config_entry_id": entry.entry_id, "reading": 100.0}, blocking=True,
    )
    freezer.move_to(start + timedelta(days=2))
    await hass.services.async_call(
        DOMAIN, "add_reading",
        {"config_entry_id": entry.entry_id, "reading": 104.8}, blocking=True,
    )

    rows = await _stats(hass, start, start + timedelta(days=3))
    assert len(rows) == 49
    assert rows[0]["sum"] == pytest.approx(0.1)
    assert rows[23]["sum"] == pytest.approx(2.4)
    assert rows[-1]["state"] == pytest.approx(104.8)
    assert rows[-1]["sum"] == pytest.approx(4.8)

    state = hass.states.get("sensor.house_last_reading")
    assert float(state.state) == 104.8
    assert state.attributes["statistic_id"] == STAT_ID
    assert float(hass.states.get("sensor.house_average_daily_usage").state) == pytest.approx(2400)
    assert float(hass.states.get("number.house_enter_reading").state) == 104.8

    # Backwards readings are rejected with a helpful error.
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN, "add_reading",
            {"config_entry_id": entry.entry_id, "reading": 50}, blocking=True,
        )

    # Typo, then correction via remove_last_reading.
    freezer.move_to(start + timedelta(days=3))
    await hass.services.async_call(
        "number", "set_value",
        {"entity_id": "number.house_enter_reading", "value": 1048.0}, blocking=True,
    )
    await hass.services.async_call(
        DOMAIN, "remove_last_reading", {"config_entry_id": entry.entry_id}, blocking=True,
    )
    rows = await _stats(hass, start, start + timedelta(days=4))
    assert len(rows) == 49
    assert rows[-1]["sum"] == pytest.approx(4.8)


async def test_backdated_reading_and_restart(
    recorder_mock: Recorder, hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    now = dt_util.parse_datetime("2026-12-10T12:00:00+00:00")
    freezer.move_to(now)
    entry = await _setup(hass)
    await hass.services.async_call(
        DOMAIN, "add_reading",
        {"config_entry_id": entry.entry_id, "reading": 10, "timestamp": "2026-12-08 12:00:00+00:00"},
        blocking=True,
    )
    await hass.services.async_call(
        DOMAIN, "add_reading", {"config_entry_id": entry.entry_id, "reading": 12}, blocking=True,
    )
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN, "add_reading",
            {"config_entry_id": entry.entry_id, "reading": 13, "timestamp": "2026-12-11 12:00:00+00:00"},
            blocking=True,
        )

    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert float(hass.states.get("sensor.house_last_reading").state) == 12
    rows = await _stats(hass, now - timedelta(days=3), now + timedelta(hours=1))
    assert len(rows) == 49
    assert rows[-1]["sum"] == pytest.approx(2.0)


async def test_config_flow_with_initial_reading(
    recorder_mock: Recorder, hass: HomeAssistant
) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"name": "Garden tap", "initial_reading": 42.5}
    )
    await hass.async_block_till_done()
    assert result["type"] == "create_entry"
    entry = result["result"]
    assert entry.data[CONF_STATISTIC_ID].startswith(f"{DOMAIN}:garden_tap_")
    assert "initial_reading" not in entry.data
    assert float(hass.states.get("sensor.garden_tap_last_reading").state) == 42.5
