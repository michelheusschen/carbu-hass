"""The Carbu Fuel Prices integration."""

from __future__ import annotations

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import CarbuApiClient
from .const import (
    CONF_COUNTRY,
    CONF_FUEL_TYPE,
    CONF_LOCATION_ID,
    CONF_POSTAL_CODE,
    DOMAIN,
    FuelType,
)
from .coordinator import CarbuFuelConfigEntry, CarbuFuelCoordinator

PLATFORMS: list[Platform] = [Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: CarbuFuelConfigEntry) -> bool:
    """Set up Carbu Fuel Prices from a config entry."""
    client = CarbuApiClient(async_get_clientsession(hass))
    coordinator = CarbuFuelCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    entry.async_on_unload(entry.add_update_listener(coordinator.async_options_updated))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: CarbuFuelConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_migrate_entry(hass: HomeAssistant, entry: CarbuFuelConfigEntry) -> bool:
    """Scope legacy station and prediction IDs to the selected location."""
    if (entry.version, entry.minor_version) >= (2, 2):
        return entry.version == 2

    location = entry.data[CONF_LOCATION_ID]
    postal = entry.data[CONF_POSTAL_CODE]
    fuel = entry.data[CONF_FUEL_TYPE]
    prefix = f"{DOMAIN}_{location}_{fuel}"
    supported = FuelType.from_code(fuel).supports_prediction(entry.data[CONF_COUNTRY])
    legacy_prediction = f"{DOMAIN}_{postal}_{fuel}_prediction"
    prediction = f"{prefix}_prediction"
    registry = er.async_get(hass)
    for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
        uid = entity.unique_id
        if entity.platform != DOMAIN or not uid.startswith(f"{DOMAIN}_"):
            continue
        if not supported and uid in {legacy_prediction, prediction}:
            registry.async_remove(entity.entity_id)
            continue
        if entry.version != 1:
            continue
        if uid == legacy_prediction:
            new_id = prediction
        elif uid.endswith(f"_{fuel}") and not uid.startswith(f"{prefix}_station_"):
            station = uid.removeprefix(f"{DOMAIN}_").removesuffix(f"_{fuel}")
            new_id = f"{prefix}_station_{station}"
        else:
            continue
        registry.async_update_entity(entity.entity_id, new_unique_id=new_id)

    devices = dr.async_get(hass)
    old = (DOMAIN, f"prediction_{postal}_{fuel}")
    current = (DOMAIN, f"prediction_{location}_{fuel}")
    for device in dr.async_entries_for_config_entry(devices, entry.entry_id):
        if not supported:
            if device.identifiers & {old, current} and not er.async_entries_for_device(
                registry, device.id, include_disabled_entities=True
            ):
                devices.async_remove_device(device.id)
        elif entry.version == 1 and old in device.identifiers:
            devices.async_update_device(
                device.id,
                new_identifiers=(device.identifiers - {old}) | {current},
            )
    hass.config_entries.async_update_entry(entry, version=2, minor_version=2)
    return True
