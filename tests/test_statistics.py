"""Price history and long-term statistics in Home Assistant Recorder."""

from datetime import timedelta
from unittest.mock import patch

import pytest
from freezegun import freeze_time
from homeassistant.components.recorder.history import get_significant_states
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
    do_adhoc_statistics,
    statistics_during_period,
)

from custom_components.carbu_fuel.api import CarbuApiClient
from custom_components.carbu_fuel.const import DOMAIN

from . import make_entry


async def test_price_history_precision(
    recorder_mock, hass, enable_custom_integrations, sample_stations_html
):
    entry = make_entry()
    entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(entry, options={"long_term_statistics": True})
    start = dt_util.utcnow().replace(minute=0, second=0, microsecond=0) + timedelta(hours=2)
    end = start + timedelta(hours=1)
    with (
        patch("custom_components.carbu_fuel.async_get_clientsession"),
        patch.object(CarbuApiClient, "_get_text", return_value=sample_stations_html) as fetch,
        patch.object(CarbuApiClient, "get_fuel_prediction", return_value=None),
        freeze_time(start - timedelta(minutes=1), real_asyncio=True) as clock,
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await async_wait_recording_done(hass)
        ids = [
            er.async_get(hass).async_get_entity_id(
                "sensor", DOMAIN, f"carbu_fuel_BE_bf_279_GO_{suffix}"
            )
            for suffix in ("station_12345", "lowest_price")
        ]
        for entity_id in ids:
            assert hass.states.get(entity_id).state == "1.649"
        clock.move_to(start + timedelta(minutes=30))
        fetch.return_value = sample_stations_html.replace(
            'data-price="1.649"', 'data-price="1.648"'
        )
        await entry.runtime_data.async_refresh()
        await async_wait_recording_done(hass)
        clock.move_to(end)
        for minute in range(0, 60, 5):
            do_adhoc_statistics(hass, start=start + timedelta(minutes=minute))
        await async_wait_recording_done(hass)
        history = await recorder_mock.async_add_executor_job(
            get_significant_states, hass, start, end, ids
        )
        hourly = await recorder_mock.async_add_executor_job(
            statistics_during_period, hass, start, end, set(ids)
        )
        for entity_id in ids:
            assert [s.state for s in history[entity_id]] == ["1.649", "1.648"]
            (row,) = hourly[entity_id]
            assert row["min"] == 1.648
            assert row["max"] == 1.649
            assert row["mean"] == pytest.approx(1.6485)

        # Turning statistics off must leave the previous hour intact.
        flow = await hass.config_entries.options.async_init(entry.entry_id)
        await hass.config_entries.options.async_configure(
            flow["flow_id"], {"long_term_statistics": False}
        )
        await async_wait_recording_done(hass)
        for entity_id in ids:
            assert "state_class" not in hass.states.get(entity_id).attributes
        clock.move_to(end + timedelta(hours=1))
        for minute in range(0, 60, 5):
            do_adhoc_statistics(hass, start=end + timedelta(minutes=minute))
        await async_wait_recording_done(hass)
        retained = await recorder_mock.async_add_executor_job(
            statistics_during_period, hass, start, end + timedelta(hours=1), set(ids)
        )
        assert retained == hourly
        assert await hass.config_entries.async_unload(entry.entry_id)


async def test_statistics_switch(hass, enable_custom_integrations, sample_stations_html):
    """Changing statistics preserves entity IDs and never affects predictions."""
    entry = make_entry()
    entry.add_to_hass(hass)
    with (
        patch("custom_components.carbu_fuel.async_get_clientsession"),
        patch.object(CarbuApiClient, "_get_text", return_value=sample_stations_html),
        patch.object(CarbuApiClient, "get_fuel_prediction", return_value=None),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        registry = er.async_get(hass)
        prices = [
            registry.async_get_entity_id("sensor", DOMAIN, f"carbu_fuel_BE_bf_279_GO_{suffix}")
            for suffix in ("station_12345", "lowest_price")
        ]
        prediction = registry.async_get_entity_id(
            "sensor", DOMAIN, "carbu_fuel_BE_bf_279_GO_prediction"
        )
        for entity_id in prices:
            assert "state_class" not in hass.states.get(entity_id).attributes
        for enabled in (True, False):
            flow = await hass.config_entries.options.async_init(entry.entry_id)
            assert flow["data_schema"]({})["long_term_statistics"] is not enabled
            await hass.config_entries.options.async_configure(
                flow["flow_id"], {"long_term_statistics": enabled}
            )
            await hass.async_block_till_done()
            for entity_id in prices:
                state = hass.states.get(entity_id)
                assert state.state == "1.649"
                assert state.attributes.get("state_class") == ("measurement" if enabled else None)
            assert "state_class" not in hass.states.get(prediction).attributes
        assert await hass.config_entries.async_unload(entry.entry_id)
