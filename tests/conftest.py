"""Test fixtures for carbu_fuel tests."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from homeassistant.core import HomeAssistant

from custom_components.carbu_fuel.api import CarbuApiClient
from custom_components.carbu_fuel.coordinator import CarbuFuelCoordinator
from custom_components.carbu_fuel.models import FuelStation, Location

from . import make_entry

FIXTURES_DIR = Path(__file__).parent / "fixtures"


@pytest.fixture
def mock_session() -> MagicMock:
    """Create a mock aiohttp ClientSession."""
    return MagicMock()


@pytest.fixture
def api_client(mock_session: MagicMock) -> CarbuApiClient:
    """Create a CarbuApiClient with a mock session."""
    return CarbuApiClient(mock_session)


@pytest.fixture
def sample_locations() -> list[Location]:
    """Return sample Location objects."""
    return [
        Location(
            location_id="BE_bf_279",
            name="Diegem",
            parent_name="Machelen",
            country="BE",
            postal_code="1831",
            latitude=50.892365,
            longitude=4.446127,
        ),
    ]


@pytest.fixture
def sample_fuel_stations() -> list[FuelStation]:
    """Return sample FuelStation objects."""
    return [
        FuelStation(
            station_id="21313",
            name="Texaco Lot",
            brand="Texaco",
            fuel_type_code="GO",
            fuel_name="Diesel (B7)",
            price=1.609,
            address="Bergensesteenweg 155, 1651 Lot",
            postal_code="1651",
            city="Lot",
            latitude=50.768739,
            longitude=4.258758,
            distance_km=5.53,
            url="https://carbu.com/belgie/index.php/station/texaco/lot/1651/21313",
            logo_url="https://carbucomstatic-5141.kxcdn.com/brandLogo/texaco.gif",
            date="15/04/26",
            country="BE",
        ),
        FuelStation(
            station_id="12345",
            name="Shell Diegem",
            brand="Shell",
            fuel_type_code="GO",
            fuel_name="Diesel (B7)",
            price=1.649,
            address="Haachtsesteenweg 10, 1831 Diegem",
            postal_code="1831",
            city="Diegem",
            latitude=50.893,
            longitude=4.447,
            distance_km=0.5,
            url="https://carbu.com/belgie/index.php/station/shell/diegem/1831/12345",
            logo_url="https://carbucomstatic-5141.kxcdn.com/brandLogo/shell.gif",
            date="16/04/26",
            country="BE",
        ),
        FuelStation(
            station_id="67890",
            name="TotalEnergies Machelen",
            brand="Totalenergies",
            fuel_type_code="GO",
            fuel_name="Diesel (B7)",
            price=1.639,
            address="Woluwelaan 50, 1830 Machelen",
            postal_code="1830",
            city="Machelen",
            latitude=50.900,
            longitude=4.440,
            distance_km=1.2,
            url="https://carbu.com/belgie/index.php/station/totalenergies/machelen/1830/67890",
            logo_url="https://carbucomstatic-5141.kxcdn.com/brandLogo/totalenergies.gif",
            date="16/04/26",
            country="BE",
        ),
    ]


@pytest.fixture
def sample_location_api_response() -> str:
    """Return a sample carbu.com location API JSON response."""
    return json.dumps(
        [
            {
                "id": "BE_bf_279",
                "n": "Diegem",
                "pn": "Machelen",
                "c": "BE",
                "cn": "Belgique",
                "pc": "1831",
                "lat": "50.892365",
                "lng": "4.446127",
            },
            {
                "id": "LU_lx_3287",
                "n": "Luxembourg",
                "pn": "Luxembourg",
                "c": "LU",
                "cn": "Luxembourg",
                "pc": "1831",
                "lat": "49.610004",
                "lng": "6.129596",
            },
        ]
    )


@pytest.fixture
def sample_stations_html() -> str:
    """Return sample carbu.com station listing HTML."""
    return (FIXTURES_DIR / "stations_be_diesel.html").read_text()


@pytest.fixture
def mock_coordinator(
    hass: HomeAssistant,
    sample_fuel_stations: list[FuelStation],
) -> CarbuFuelCoordinator:
    """Create a mock coordinator with sample data."""
    coordinator = CarbuFuelCoordinator(hass, make_entry(), MagicMock(spec=CarbuApiClient))
    coordinator.data = {s.station_id: s for s in sample_fuel_stations}
    return coordinator
