"""Tests for the CarbuFuelCoordinator."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest
from homeassistant.helpers.update_coordinator import UpdateFailed

from custom_components.carbu_fuel.api import CarbuApiClient, CarbuApiConnectionError
from custom_components.carbu_fuel.coordinator import CarbuFuelCoordinator
from custom_components.carbu_fuel.models import FuelPrediction, FuelStation

from . import make_entry


async def test_successful_fetch(
    hass,
    sample_fuel_stations: list[FuelStation],
) -> None:
    """Test that coordinator stores station data on successful fetch."""
    mock_client = MagicMock(spec=CarbuApiClient)
    mock_client.get_fuel_stations = AsyncMock(return_value=sample_fuel_stations)
    mock_client.get_fuel_prediction = AsyncMock(
        return_value=FuelPrediction(
            trend_percent=-1.2,
            baseline_date="17/04/2026",
            forecast_date="22/04/2026",
            baseline_price=1.8,
            predicted_price=1.78,
        )
    )

    coordinator = CarbuFuelCoordinator(hass, make_entry(), mock_client)

    data = await coordinator._async_update_data()

    assert len(data) == 3
    assert "21313" in data
    assert "12345" in data
    assert "67890" in data
    assert data["21313"].price == 1.609
    assert data["12345"].name == "Shell Diegem"
    assert coordinator.prediction is not None
    assert coordinator.prediction.trend_percent == -1.2


async def test_api_error_raises_update_failed(hass) -> None:
    """Test that API errors are wrapped in UpdateFailed."""
    mock_client = MagicMock(spec=CarbuApiClient)
    mock_client.get_fuel_stations = AsyncMock(side_effect=CarbuApiConnectionError("timeout"))
    mock_client.get_fuel_prediction = AsyncMock(return_value=None)

    coordinator = CarbuFuelCoordinator(hass, make_entry(), mock_client)

    with pytest.raises(UpdateFailed, match="Error fetching"):
        await coordinator._async_update_data()


async def test_empty_station_list(hass) -> None:
    """Test that coordinator handles empty station lists."""
    mock_client = MagicMock(spec=CarbuApiClient)
    mock_client.get_fuel_stations = AsyncMock(return_value=[])
    mock_client.get_fuel_prediction = AsyncMock(return_value=None)

    coordinator = CarbuFuelCoordinator(hass, make_entry(), mock_client)

    data = await coordinator._async_update_data()

    assert data == {}


async def test_prediction_error_does_not_fail_station_update(
    hass,
    sample_fuel_stations: list[FuelStation],
) -> None:
    """Test that prediction fetch errors do not fail station refresh."""
    mock_client = MagicMock(spec=CarbuApiClient)
    mock_client.get_fuel_stations = AsyncMock(return_value=sample_fuel_stations)
    mock_client.get_fuel_prediction = AsyncMock(side_effect=CarbuApiConnectionError("timeout"))

    coordinator = CarbuFuelCoordinator(hass, make_entry(), mock_client)

    data = await coordinator._async_update_data()

    assert len(data) == 3
    assert coordinator.prediction is None


@pytest.mark.parametrize("country", ["FR", "LU"])
async def test_non_belgian_entry_skips_forecast(hass, country):
    client = AsyncMock(spec=CarbuApiClient)
    client.get_fuel_stations.return_value = []
    coordinator = CarbuFuelCoordinator(
        hass, make_entry(country=country, location_id=f"{country}_town"), client
    )
    await coordinator._async_update_data()
    client.get_fuel_prediction.assert_not_awaited()
    assert not coordinator.supports_prediction
