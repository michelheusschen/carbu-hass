"""Sensor entities for the Carbu Fuel Prices integration."""

from __future__ import annotations

from operator import attrgetter
from typing import TYPE_CHECKING, Any

from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.const import PERCENTAGE
from homeassistant.core import callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import CarbuFuelCoordinator
from .models import FuelStation

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.entity_platform import AddEntitiesCallback

    from .coordinator import CarbuFuelConfigEntry


PARALLEL_UPDATES = 0


def _station_prefix(coordinator: CarbuFuelCoordinator) -> str:
    """Return the prefix shared by this entry's station sensors."""
    return f"{DOMAIN}_{coordinator.location_id}_{coordinator.fuel_type.code}_station_"


def _station_attributes(station: FuelStation) -> dict[str, Any]:
    """Return station details shared by price and lowest-price sensors."""
    return {
        "station_name": station.name,
        "brand": station.brand,
        "fuel_name": station.fuel_name,
        "address": station.address,
        "postal_code": station.postal_code,
        "city": station.city,
        "distance_km": round(station.distance_km, 2),
        "date": station.date,
        "url": station.url,
        "latitude": station.latitude,
        "longitude": station.longitude,
        "station_id": station.station_id,
        "country": station.country,
    }


async def async_setup_entry(
    hass: HomeAssistant,
    entry: CarbuFuelConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up sensor entities from a config entry."""
    coordinator = entry.runtime_data

    async_add_entities([CarbuFuelLowestPriceSensor(coordinator)])

    if coordinator.supports_prediction:
        async_add_entities([CarbuFuelPredictionSensor(coordinator)])

    registry = er.async_get(hass)
    devices = dr.async_get(hass)
    prefix = _station_prefix(coordinator)
    missing: set[str] = set()
    loaded: set[str] = set()

    @callback
    def _sync_stations() -> None:
        """Give missing stations a second refresh unless the user excluded them."""
        if not coordinator.last_update_success:
            return

        expected = {f"{prefix}{station_id}": station_id for station_id in coordinator.data}
        # Load previously registered stations even during a price outage.
        new = {uid for uid, key in expected.items() if coordinator.data[key].price is not None}
        missing.update(f"{prefix}{key}" for key in coordinator.excluded_station_ids)
        absent = set()
        for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
            if entity.platform != DOMAIN or not entity.unique_id.startswith(prefix):
                continue
            if entity.unique_id in expected:
                new.add(entity.unique_id)
                continue
            if entity.unique_id not in missing:
                absent.add(entity.unique_id)
                continue
            loaded.discard(entity.unique_id)
            registry.async_remove(entity.entity_id)
            if entity.device_id and not er.async_entries_for_device(
                registry, entity.device_id, include_disabled_entities=True
            ):
                devices.async_remove_device(entity.device_id)

        missing.clear()
        missing.update(absent)
        new -= loaded
        if new:
            async_add_entities([CarbuFuelStationSensor(coordinator, expected[key]) for key in new])
            loaded.update(new)

    _sync_stations()
    entry.async_on_unload(coordinator.async_add_listener(_sync_stations))


class CarbuFuelStationSensor(CoordinatorEntity[CarbuFuelCoordinator], SensorEntity):
    """Sensor entity representing a fuel station's price.

    State: the fuel price (e.g. 1.609 €/L).
    Attributes: station details (name, brand, address, distance, etc.).
    """

    _attr_icon = "mdi:gas-station"
    _attr_native_unit_of_measurement = "€/L"
    _attr_suggested_display_precision = 3
    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: CarbuFuelCoordinator,
        station_id: str,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator)
        if coordinator.statistics_enabled:
            self._attr_state_class = SensorStateClass.MEASUREMENT
        self._station_id = station_id

        self._attr_unique_id = f"{_station_prefix(coordinator)}{station_id}"

        self._attr_name = coordinator.fuel_type.label

    @property
    def _station(self) -> FuelStation | None:
        """Get the current station data from the coordinator."""
        if self.coordinator.data is None:
            return None
        return self.coordinator.data.get(self._station_id)

    @property
    def available(self) -> bool:
        """Return True if station data is available."""
        return super().available and self.native_value is not None

    @property
    def native_value(self) -> float | None:
        """Return the fuel price."""
        station = self._station
        return station.price if station else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return station details as extra state attributes."""
        station = self._station
        if station is None:
            return {}

        return _station_attributes(station)

    @property
    def entity_picture(self) -> str | None:
        """Return the station logo URL."""
        station = self._station
        return station.logo_url if station else None

    @property
    def device_info(self) -> dr.DeviceInfo:
        """Identify the physical station independently of fuel type."""
        station = self._station
        if station is None:
            return dr.DeviceInfo(
                identifiers={(DOMAIN, self._station_id)},
            )

        return dr.DeviceInfo(
            identifiers={(DOMAIN, self._station_id)},
            name=station.name,
            manufacturer=station.brand,
            model="Fuel Station",
            configuration_url=station.url,
        )


class CarbuFuelLowestPriceSensor(CoordinatorEntity[CarbuFuelCoordinator], SensorEntity):
    """Sensor entity representing the lowest available station price for an entry."""

    _attr_icon = "mdi:cash-check"
    _attr_native_unit_of_measurement = "€/L"
    _attr_suggested_display_precision = 3

    def __init__(self, coordinator: CarbuFuelCoordinator) -> None:
        """Initialize the lowest-price sensor."""
        super().__init__(coordinator)
        if coordinator.statistics_enabled:
            self._attr_state_class = SensorStateClass.MEASUREMENT
        self._attr_unique_id = (
            f"{DOMAIN}_{coordinator.location_id}_{coordinator.fuel_type.code}_lowest_price"
        )
        self._attr_name = f"{coordinator.postal_code} {coordinator.fuel_type.label} lowest price"

    @property
    def _lowest_station(self) -> FuelStation | None:
        """Return the station with the lowest current price."""
        priced = (
            station for station in self.coordinator.data.values() if station.price is not None
        )
        return min(priced, key=attrgetter("price"), default=None)

    @property
    def available(self) -> bool:
        """Return True if at least one station is available."""
        return super().available and any(
            station.price is not None for station in self.coordinator.data.values()
        )

    @property
    def native_value(self) -> float | None:
        """Return the lowest station price."""
        station = self._lowest_station
        return station.price if station else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return details for the station currently offering the lowest price."""
        station = self._lowest_station
        if station is None:
            return {}

        return {
            **_station_attributes(station),
            "location_id": self.coordinator.location_id,
            "town": self.coordinator.town,
            "entry_postal_code": self.coordinator.postal_code,
            "entry_title": self.coordinator.config_entry.title,
        }


class CarbuFuelPredictionSensor(CoordinatorEntity[CarbuFuelCoordinator], SensorEntity):
    """Sensor entity representing upcoming market-level fuel trend prediction."""

    _attr_icon = "mdi:chart-line"
    _attr_has_entity_name = True
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_suggested_display_precision = 3

    def __init__(self, coordinator: CarbuFuelCoordinator) -> None:
        """Initialize the prediction sensor."""
        super().__init__(coordinator)
        self._attr_unique_id = (
            f"{DOMAIN}_{coordinator.location_id}_{coordinator.fuel_type.code}_prediction"
        )
        self._attr_name = f"{coordinator.fuel_type.label} prediction"

    @property
    def available(self) -> bool:
        """Return True if prediction data is available."""
        return super().available and self.coordinator.prediction is not None

    @property
    def native_value(self) -> float | None:
        """Return the prediction trend percentage."""
        prediction = self.coordinator.prediction
        return prediction.trend_percent if prediction else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return prediction metadata."""
        prediction = self.coordinator.prediction
        if prediction is None:
            return {}

        return {
            "baseline_date": prediction.baseline_date,
            "forecast_date": prediction.forecast_date,
            "forecast_date_is_estimate": True,
            "baseline_price": prediction.baseline_price,
            "predicted_price": prediction.predicted_price,
            "method": "Carbu Belgian maximum price (+5 chart marker)",
        }

    @property
    def device_info(self) -> dr.DeviceInfo:
        """Return device info for the prediction sensor."""
        return dr.DeviceInfo(
            identifiers={
                (
                    DOMAIN,
                    f"prediction_{self.coordinator.location_id}_{self.coordinator.fuel_type.code}",
                )
            },
            name=f"{self.coordinator.postal_code} {self.coordinator.fuel_type.label}",
            model="Fuel Price Prediction",
            manufacturer="carbu.com",
        )
