"""Tests for the CarbuFuelStationSensor."""

from __future__ import annotations

from unittest.mock import patch

import pytest
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from custom_components.carbu_fuel.api import CarbuApiClient
from custom_components.carbu_fuel.const import DOMAIN, FuelType
from custom_components.carbu_fuel.coordinator import CarbuFuelCoordinator
from custom_components.carbu_fuel.models import FuelPrediction
from custom_components.carbu_fuel.sensor import (
    CarbuFuelLowestPriceSensor,
    CarbuFuelPredictionSensor,
    CarbuFuelStationSensor,
)

from . import make_entry


class TestCarbuFuelStationSensor:
    """Tests for the fuel station sensor entity."""

    def test_native_value_returns_price(
        self,
        mock_coordinator: CarbuFuelCoordinator,
    ) -> None:
        """Test that native_value returns the station price."""
        sensor = CarbuFuelStationSensor(mock_coordinator, "21313")
        assert sensor.native_value == 1.609

    def test_native_value_returns_none_when_station_missing(
        self,
        mock_coordinator: CarbuFuelCoordinator,
    ) -> None:
        """Test that native_value returns None for unknown station."""
        sensor = CarbuFuelStationSensor(mock_coordinator, "nonexistent")
        assert sensor.native_value is None

    def test_extra_state_attributes(
        self,
        mock_coordinator: CarbuFuelCoordinator,
    ) -> None:
        """Test that extra_state_attributes contain station details."""
        sensor = CarbuFuelStationSensor(mock_coordinator, "21313")
        attrs = sensor.extra_state_attributes

        assert attrs["station_name"] == "Texaco Lot"
        assert attrs["brand"] == "Texaco"
        assert attrs["fuel_name"] == "Diesel (B7)"
        assert attrs["address"] == "Bergensesteenweg 155, 1651 Lot"
        assert attrs["city"] == "Lot"
        assert attrs["distance_km"] == 5.53
        assert attrs["station_id"] == "21313"
        assert attrs["country"] == "BE"

    def test_extra_state_attributes_empty_when_station_missing(
        self,
        mock_coordinator: CarbuFuelCoordinator,
    ) -> None:
        """Test that extra_state_attributes returns empty dict for missing station."""
        sensor = CarbuFuelStationSensor(mock_coordinator, "nonexistent")
        assert sensor.extra_state_attributes == {}

    def test_unique_id_format(
        self,
        mock_coordinator: CarbuFuelCoordinator,
    ) -> None:
        """Test unique_id format includes domain, station_id, and fuel type."""
        sensor = CarbuFuelStationSensor(mock_coordinator, "21313")
        assert sensor.unique_id == "carbu_fuel_BE_bf_279_GO_station_21313"

    def test_metadata(
        self,
        mock_coordinator: CarbuFuelCoordinator,
    ) -> None:
        sensor = CarbuFuelStationSensor(mock_coordinator, "21313")
        assert sensor.name == "Diesel (B7)"
        assert sensor.native_unit_of_measurement == "€/L"
        assert sensor.suggested_display_precision == 3

    def test_entity_picture(
        self,
        mock_coordinator: CarbuFuelCoordinator,
    ) -> None:
        """Test that entity_picture returns the logo URL."""
        sensor = CarbuFuelStationSensor(mock_coordinator, "21313")
        assert sensor.entity_picture == (
            "https://carbucomstatic-5141.kxcdn.com/brandLogo/texaco.gif"
        )

    def test_available_when_station_exists(
        self,
        mock_coordinator: CarbuFuelCoordinator,
    ) -> None:
        """Test that sensor is available when station data exists."""
        assert CarbuFuelStationSensor(mock_coordinator, "21313").available

    def test_not_available_when_station_missing(
        self,
        mock_coordinator: CarbuFuelCoordinator,
    ) -> None:
        """Test that sensor is not available when station data is missing."""
        sensor = CarbuFuelStationSensor(mock_coordinator, "nonexistent")
        assert not sensor.available

    def test_multiple_stations_have_unique_ids(
        self,
        mock_coordinator: CarbuFuelCoordinator,
    ) -> None:
        """Test that different stations produce different unique_ids."""
        sensor1 = CarbuFuelStationSensor(mock_coordinator, "21313")
        sensor2 = CarbuFuelStationSensor(mock_coordinator, "12345")
        sensor3 = CarbuFuelStationSensor(mock_coordinator, "67890")

        unique_ids = {sensor1.unique_id, sensor2.unique_id, sensor3.unique_id}
        assert len(unique_ids) == 3


class TestCarbuFuelPredictionSensor:
    """Tests for the prediction sensor entity."""

    def test_prediction_sensor_state_and_attributes(
        self,
        mock_coordinator: CarbuFuelCoordinator,
    ) -> None:
        """Test that prediction sensor exposes trend and forecast attributes."""
        mock_coordinator.prediction = FuelPrediction(
            trend_percent=-1.234,
            baseline_date="17/04/2026",
            forecast_date="22/04/2026",
            baseline_price=1.812,
            predicted_price=1.79,
        )

        sensor = CarbuFuelPredictionSensor(mock_coordinator)

        assert sensor.native_value == -1.234
        assert sensor.extra_state_attributes["forecast_date"] == "22/04/2026"
        assert sensor.extra_state_attributes["predicted_price"] == 1.79
        assert sensor.state_class is None


class TestCarbuFuelLowestPriceSensor:
    """Tests for the lowest-price summary sensor entity."""

    def test_lowest_price_sensor_state_and_attributes(
        self,
        mock_coordinator: CarbuFuelCoordinator,
    ) -> None:
        """Test that lowest-price sensor exposes the cheapest station details."""
        sensor = CarbuFuelLowestPriceSensor(mock_coordinator)

        assert sensor.native_value == 1.609
        assert sensor.name == "1831 Diesel (B7) lowest price"
        assert sensor.unique_id == "carbu_fuel_BE_bf_279_GO_lowest_price"

        attrs = sensor.extra_state_attributes
        assert attrs["station_name"] == "Texaco Lot"
        assert attrs["station_id"] == "21313"
        assert attrs["entry_postal_code"] == "1831"
        assert attrs["town"] == "Diegem"
        assert attrs["entry_title"] == "Diegem 1831 — Diesel (B7)"
        assert sensor.suggested_display_precision == 3

    def test_lowest_price_sensor_uses_custom_entry_title(
        self,
        mock_coordinator: CarbuFuelCoordinator,
    ) -> None:
        """Test that entry_title attribute follows the coordinator title."""
        entry = mock_coordinator.config_entry
        entry.add_to_hass(mock_coordinator.hass)
        mock_coordinator.hass.config_entries.async_update_entry(
            entry, title="Custom Dashboard Title"
        )
        sensor = CarbuFuelLowestPriceSensor(mock_coordinator)

        assert sensor.extra_state_attributes["entry_title"] == "Custom Dashboard Title"

    def test_lowest_price_sensor_unavailable_without_stations(
        self,
        mock_coordinator: CarbuFuelCoordinator,
    ) -> None:
        """Test that lowest-price sensor is unavailable when no data exists."""
        mock_coordinator.data = {}
        sensor = CarbuFuelLowestPriceSensor(mock_coordinator)

        assert sensor.native_value is None
        assert sensor.extra_state_attributes == {}


@pytest.mark.parametrize("fuel", FuelType)
async def test_station_lifecycle(hass, enable_custom_integrations, sample_stations_html, fuel):
    entry = make_entry(fuel=fuel.code)
    entry.add_to_hass(hass)
    registry = er.async_get(hass)

    def station():
        return registry.async_get_entity_id(
            "sensor", DOMAIN, f"carbu_fuel_BE_bf_279_{fuel.code}_station_12345"
        )

    async def refresh(page):
        fetch.return_value = page
        await entry.runtime_data.async_refresh()
        await hass.async_block_till_done()

    with (
        patch("custom_components.carbu_fuel.async_get_clientsession"),
        patch.object(CarbuApiClient, "_get_text", return_value=sample_stations_html) as fetch,
        patch.object(CarbuApiClient, "get_fuel_prediction", return_value=None),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        original = station()
        assert original
        device = registry.async_get(original).device_id
        registered = dr.async_get(hass).async_get(device)
        assert (DOMAIN, "12345") in registered.identifiers
        assert registered.name == "Shell Diegem"
        assert registered.manufacturer == "Shell"
        await refresh("<html>Maintenance</html>")
        assert not entry.runtime_data.last_update_success
        assert station() == original
        changed = sample_stations_html.replace("station-content", "new-row", 2)
        for _ in range(2):
            await refresh(changed)
            assert not entry.runtime_data.last_update_success
            assert station() == original
        empty = '<div class="stations-grid"></div>'
        await refresh(empty)
        assert station() == original
        assert hass.states.get(original).state == "unavailable"
        await refresh(sample_stations_html)
        assert hass.states.get(original).state == "1.649"
        await refresh(empty)
        await refresh(empty)
        assert station() is None
        assert dr.async_get(hass).async_get(device) is None
        await refresh(sample_stations_html)
        assert hass.states.get(station()).state == "1.649"
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
        assert hass.states.get(station()).state == "1.649"
        assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize("disabled", [False, True])
async def test_migration_and_overlapping_entries(
    hass, enable_custom_integrations, sample_stations_html, disabled
):
    first = make_entry(fuel="GO_plus")
    second = make_entry("BE_other", "GO_plus")
    first.add_to_hass(hass)
    registry = er.async_get(hass)
    devices = dr.async_get(hass)
    prediction_device = devices.async_get_or_create(
        config_entry_id=first.entry_id, identifiers={(DOMAIN, "prediction_1831_GO_plus")}
    )
    prediction = registry.async_get_or_create(
        "sensor",
        DOMAIN,
        "carbu_fuel_1831_GO_plus_prediction",
        config_entry=first,
        device_id=prediction_device.id,
    )
    station = registry.async_get_or_create(
        "sensor", DOMAIN, "carbu_fuel_12345_GO_plus", config_entry=first
    )
    registry.async_update_entity(station.entity_id, name="My pump")
    with (
        patch("custom_components.carbu_fuel.async_get_clientsession"),
        patch.object(CarbuApiClient, "_get_text", return_value=sample_stations_html) as fetch,
        patch.object(CarbuApiClient, "get_fuel_prediction", return_value=None),
    ):
        for entry in (first, second):
            if entry is second:
                second.add_to_hass(hass)
            assert await hass.config_entries.async_setup(entry.entry_id)
            await hass.async_block_till_done()
            assert entry.version == 2
            assert len(er.async_entries_for_config_entry(registry, entry.entry_id)) == 3
        migrated = registry.async_get(station.entity_id)
        assert migrated.name == "My pump"
        assert migrated.unique_id == "carbu_fuel_BE_bf_279_GO_plus_station_12345"
        assert registry.async_get(prediction.entity_id).device_id == prediction_device.id
        assert (
            registry.async_get(prediction.entity_id).unique_id
            == "carbu_fuel_BE_bf_279_GO_plus_prediction"
        )
        other = registry.async_get_entity_id(
            "sensor", DOMAIN, "carbu_fuel_BE_other_GO_plus_station_12345"
        )
        # Newer HA registries scope device records to individual config entries.
        other_device_id = registry.async_get(other).device_id
        if disabled:
            registry.async_update_entity(other, disabled_by=er.RegistryEntryDisabler.USER)
            await hass.async_block_till_done()
        for device_id in (migrated.device_id, other_device_id):
            assert (DOMAIN, "12345") in devices.async_get(device_id).identifiers
        fetch.return_value = '<div class="stations-grid"></div>'
        for _ in range(2):
            await first.runtime_data.async_refresh()
            await hass.async_block_till_done()
        assert devices.async_get(other_device_id)
        assert registry.async_get(other).device_id == other_device_id
        if disabled:
            assert registry.async_get(other).disabled
        else:
            assert hass.states.get(other).state == "1.649"
        for entry in (first, second):
            assert await hass.config_entries.async_unload(entry.entry_id)


async def test_unpriced_station_survives_refresh_and_reload(
    hass, enable_custom_integrations, sample_stations_html
):
    entry = make_entry()
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    with (
        patch("custom_components.carbu_fuel.async_get_clientsession"),
        patch.object(CarbuApiClient, "_get_text", return_value=sample_stations_html) as fetch,
        patch.object(CarbuApiClient, "get_fuel_prediction", return_value=None),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        station = registry.async_get_entity_id(
            "sensor", DOMAIN, "carbu_fuel_BE_bf_279_GO_station_12345"
        )
        lowest = registry.async_get_entity_id(
            "sensor", DOMAIN, "carbu_fuel_BE_bf_279_GO_lowest_price"
        )
        registry.async_update_entity(station, name="My pump")
        device = registry.async_get(station).device_id
        for price in ("invalid", "nan", "0", ""):
            fetch.return_value = sample_stations_html.replace(
                'data-price="1.649"', f'data-price="{price}"'
            )
            await entry.runtime_data.async_refresh()
            await hass.async_block_till_done()
            assert entry.runtime_data.last_update_success
            assert registry.async_get(station).name == "My pump"
            assert hass.states.get(station).state == "unavailable"
            assert hass.states.get(lowest).state == "unavailable"
        fetch.return_value = fetch.return_value.replace("1651 Lot", "1831 Lot")
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
        assert hass.states.get(station).state == "unavailable"
        assert hass.states.get(lowest).state == "1.609"
        fetch.return_value = sample_stations_html
        await entry.runtime_data.async_refresh()
        await hass.async_block_till_done()
        assert hass.states.get(station).state == "1.649"
        assert registry.async_get(station).device_id == device
        assert registry.async_get(station).name == "My pump"
        assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize("country", ["FR", "LU"])
@pytest.mark.parametrize("version", [1, 2])
async def test_remove_unsupported_prediction_on_upgrade(
    hass, enable_custom_integrations, sample_stations_html, country, version
):
    location = f"{country}_town"
    entry = make_entry(location, country=country, version=version)
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    devices = dr.async_get(hass)
    key = "1831" if version == 1 else location
    device = devices.async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={(DOMAIN, f"prediction_{key}_GO")}
    )
    prediction = registry.async_get_or_create(
        "sensor",
        DOMAIN,
        f"carbu_fuel_{key}_GO_prediction",
        config_entry=entry,
        device_id=device.id,
        disabled_by=er.RegistryEntryDisabler.USER,
    )
    with (
        patch("custom_components.carbu_fuel.async_get_clientsession"),
        patch.object(CarbuApiClient, "_get_text", return_value=sample_stations_html),
        patch.object(CarbuApiClient, "get_fuel_prediction") as forecast,
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        forecast.assert_not_awaited()
        assert (entry.version, entry.minor_version) == (2, 2)
        assert registry.async_get(prediction.entity_id) is None
        assert devices.async_get(device.id) is None
        assert len(er.async_entries_for_config_entry(registry, entry.entry_id)) == 2
        assert await hass.config_entries.async_unload(entry.entry_id)


async def test_change_search_area(hass, enable_custom_integrations, sample_stations_html):
    """Changing area removes known out-of-scope stations after a successful refresh."""
    entry = make_entry()
    entry.add_to_hass(hass)
    with (
        patch("custom_components.carbu_fuel.async_get_clientsession"),
        patch.object(CarbuApiClient, "_get_text", return_value=sample_stations_html) as fetch,
        patch.object(CarbuApiClient, "get_fuel_prediction", return_value=None),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        registry = er.async_get(hass)
        lowest = registry.async_get_entity_id(
            "sensor", DOMAIN, "carbu_fuel_BE_bf_279_GO_lowest_price"
        )
        assert hass.states.get(lowest).state == "1.649"
        assert not entry.options
        for radius, price, postal in [
            ("5", "1.639", "1830"),
            ("10", "1.609", "1651"),
            ("5", "1.639", "1830"),
            ("0", "1.649", "1831"),
        ]:
            flow = await hass.config_entries.options.async_init(entry.entry_id)
            await hass.config_entries.options.async_configure(
                flow["flow_id"], {"radius_km": radius}
            )
            await hass.async_block_till_done()
            assert entry.options["radius_km"] == radius
            state = hass.states.get(lowest)
            assert state.state == price
            assert state.attributes["postal_code"] == postal
            assert state.attributes["entry_postal_code"] == "1831"
            station_id = state.attributes["station_id"]
            station = registry.async_get_entity_id(
                "sensor", DOMAIN, f"carbu_fuel_BE_bf_279_GO_station_{station_id}"
            )
            assert hass.states.get(station).state == price
            assert (
                len(er.async_entries_for_config_entry(registry, entry.entry_id))
                == {"5": 4, "10": 5, "0": 3}[radius]
            )
        assert fetch.await_count == 5
        assert await hass.config_entries.async_unload(entry.entry_id)


async def test_failed_area_change_keeps_entities(
    hass, enable_custom_integrations, sample_stations_html
):
    entry = make_entry()
    entry.add_to_hass(hass)
    with (
        patch("custom_components.carbu_fuel.async_get_clientsession"),
        patch.object(CarbuApiClient, "_get_text", return_value=sample_stations_html) as fetch,
        patch.object(CarbuApiClient, "get_fuel_prediction", return_value=None),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        registry = er.async_get(hass)
        hass.config_entries.async_update_entry(entry, options={"radius_km": "10"})
        await hass.async_block_till_done()
        uid = "carbu_fuel_BE_bf_279_GO_station_21313"
        original = registry.async_get_entity_id("sensor", DOMAIN, uid)
        assert original
        fetch.return_value = "<html>maintenance</html>"
        hass.config_entries.async_update_entry(entry, options={"radius_km": "5"})
        await hass.async_block_till_done()
        assert not entry.runtime_data.last_update_success
        assert registry.async_get(original)
        fetch.return_value = sample_stations_html
        await entry.runtime_data.async_refresh()
        await hass.async_block_till_done()
        assert registry.async_get(original) is None
        assert await hass.config_entries.async_unload(entry.entry_id)
