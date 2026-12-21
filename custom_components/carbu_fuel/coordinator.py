"""DataUpdateCoordinator for the Carbu Fuel Prices integration."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from homeassistant.config_entries import ConfigEntry
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import CarbuApiClient, CarbuApiError
from .const import (
    CONF_COUNTRY,
    CONF_FUEL_TYPE,
    CONF_LOCATION_ID,
    CONF_POSTAL_CODE,
    CONF_TOWN,
    DEFAULT_SCAN_INTERVAL,
    FuelType,
)
from .models import FuelPrediction, FuelStation

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)


type CarbuFuelConfigEntry = ConfigEntry[CarbuFuelCoordinator]


class CarbuFuelCoordinator(DataUpdateCoordinator[dict[str, FuelStation]]):
    """Coordinator to fetch fuel prices for one location and fuel type.

    Data is stored as a dict mapping station_id -> FuelStation.
    """

    config_entry: CarbuFuelConfigEntry

    def __init__(
        self, hass: HomeAssistant, entry: CarbuFuelConfigEntry, api_client: CarbuApiClient
    ) -> None:
        """Initialize the coordinator for one configured location and fuel."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=entry.title,
            update_interval=DEFAULT_SCAN_INTERVAL,
        )
        self.api_client = api_client
        self.country = entry.data[CONF_COUNTRY]
        self.town = entry.data[CONF_TOWN]
        self.postal_code = entry.data[CONF_POSTAL_CODE]
        self.location_id = entry.data[CONF_LOCATION_ID]
        self.fuel_type = FuelType.from_code(entry.data[CONF_FUEL_TYPE])
        self.prediction: FuelPrediction | None = None

    @property
    def supports_prediction(self) -> bool:
        """Carbu provides a Belgian maximum-price feed for selected fuels."""
        return self.fuel_type.supports_prediction(self.country)

    async def _async_update_data(self) -> dict[str, FuelStation]:
        """Fetch fuel station data from carbu.com."""
        try:
            stations = await self.api_client.get_fuel_stations(
                country=self.country,
                town=self.town,
                postal_code=self.postal_code,
                location_id=self.location_id,
                fuel_type=self.fuel_type,
            )
        except CarbuApiError as err:
            raise UpdateFailed(
                f"Error fetching {self.fuel_type.label} prices for {self.postal_code}: {err}"
            ) from err

        self.prediction = None
        if self.supports_prediction:
            try:
                self.prediction = await self.api_client.get_fuel_prediction(self.fuel_type)
            except CarbuApiError as err:
                _LOGGER.debug(
                    "Prediction unavailable for %s at %s: %s",
                    self.fuel_type.label,
                    self.postal_code,
                    err,
                )

        _LOGGER.debug(
            "Fetched %d stations for %s at %s",
            len(stations),
            self.fuel_type.label,
            self.postal_code,
        )

        return {station.station_id: station for station in stations}
