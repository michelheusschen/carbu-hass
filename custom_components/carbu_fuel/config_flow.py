"""Config flow for the Carbu Fuel Prices integration."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    BooleanSelector,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)

from .api import CarbuApiClient, CarbuApiError, CarbuApiParseError, CarbuNoStationsError
from .const import (
    CONF_COUNTRY,
    CONF_FUEL_TYPE,
    CONF_LOCATION_ID,
    CONF_POSTAL_CODE,
    CONF_RADIUS,
    CONF_STATISTICS,
    CONF_TOWN,
    DOMAIN,
    POSTAL_ONLY,
    SUPPORTED_COUNTRIES,
    FuelType,
)
from .models import Location

try:
    import probatio as vol  # type: ignore[import-not-found]
except ModuleNotFoundError:
    # Older Home Assistant versions use Voluptuous for config flow forms.
    import voluptuous as vol  # type: ignore[no-redef]


def _radius_selector() -> SelectSelector:
    """Offer the same area choices during setup and later changes."""
    return SelectSelector(
        SelectSelectorConfig(
            options=[POSTAL_ONLY, "5", "10"],
            translation_key=CONF_RADIUS,
            mode=SelectSelectorMode.DROPDOWN,
        )
    )


class CarbuFuelConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Carbu Fuel Prices."""

    VERSION = 2
    MINOR_VERSION = 2

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> CarbuOptionsFlow:
        """Configure an existing entry."""
        return CarbuOptionsFlow()

    def __init__(self) -> None:
        """Initialize the config flow."""
        self._data: dict[str, Any] = {}
        self._locations: list[Location] = []

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Handle the first step: country and postal code."""
        errors: dict[str, str] = {}

        if user_input is not None:
            self._data.update(user_input)

            session = async_get_clientsession(self.hass)
            client = CarbuApiClient(session)

            try:
                self._locations = await client.get_locations(
                    postal_code=user_input[CONF_POSTAL_CODE],
                    country=user_input[CONF_COUNTRY],
                )
            except CarbuApiParseError:
                errors["base"] = "unexpected_response"
            except CarbuApiError:
                errors["base"] = "cannot_connect"
            else:
                if not self._locations:
                    errors[CONF_POSTAL_CODE] = "no_locations_found"
                elif len(self._locations) == 1:
                    loc = self._locations[0]
                    self._data[CONF_TOWN] = loc.name
                    self._data[CONF_LOCATION_ID] = loc.location_id
                    return await self.async_step_fuel_type()
                else:
                    return await self.async_step_town()

        schema = vol.Schema(
            {
                vol.Required(CONF_COUNTRY, default="BE"): SelectSelector(
                    SelectSelectorConfig(
                        options=SUPPORTED_COUNTRIES,
                        mode=SelectSelectorMode.DROPDOWN,
                    )
                ),
                vol.Required(CONF_POSTAL_CODE): str,
            }
        )

        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(schema, user_input),
            errors=errors,
        )

    async def async_step_town(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Handle the town selection step."""
        if user_input is not None:
            selected_location_id = user_input[CONF_TOWN]
            location = next(
                (loc for loc in self._locations if loc.location_id == selected_location_id),
                None,
            )
            if location:
                self._data[CONF_TOWN] = location.name
                self._data[CONF_LOCATION_ID] = location.location_id
                return await self.async_step_fuel_type()

        town_options = [
            SelectOptionDict(
                value=loc.location_id,
                label=f"{loc.name} ({loc.parent_name})" if loc.parent_name else loc.name,
            )
            for loc in self._locations
        ]

        schema = vol.Schema(
            {
                vol.Required(CONF_TOWN): SelectSelector(
                    SelectSelectorConfig(
                        options=town_options,
                        mode=SelectSelectorMode.DROPDOWN,
                    )
                ),
            }
        )

        return self.async_show_form(
            step_id="town",
            data_schema=self.add_suggested_values_to_schema(schema, user_input),
        )

    async def async_step_fuel_type(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the fuel type selection step."""
        errors: dict[str, str] = {}

        if user_input is not None:
            radius = user_input.get(CONF_RADIUS, POSTAL_ONLY)
            selected_fuel_code = user_input[CONF_FUEL_TYPE]
            fuel_type = FuelType.from_code(selected_fuel_code)

            # Validate that this location+fuel combination currently returns stations.
            session = async_get_clientsession(self.hass)
            client = CarbuApiClient(session)
            try:
                stations = await client.get_fuel_stations(
                    country=self._data[CONF_COUNTRY],
                    town=self._data[CONF_TOWN],
                    postal_code=self._data[CONF_POSTAL_CODE],
                    location_id=self._data[CONF_LOCATION_ID],
                    fuel_type=fuel_type,
                    radius_km=int(radius),
                )
            except CarbuNoStationsError:
                errors[CONF_FUEL_TYPE] = "no_stations_for_fuel"
            except CarbuApiParseError:
                errors["base"] = "unexpected_response"
            except CarbuApiError:
                errors["base"] = "cannot_connect"
            else:
                if not any(station.price is not None for station in stations):
                    errors[CONF_FUEL_TYPE] = "no_stations_for_fuel"

            if not errors:
                self._data[CONF_FUEL_TYPE] = selected_fuel_code

                unique_id = f"{self._data[CONF_LOCATION_ID]}_{self._data[CONF_FUEL_TYPE]}"
                await self.async_set_unique_id(unique_id)
                self._abort_if_unique_id_configured()

                title = (
                    f"{self._data[CONF_TOWN]} {self._data[CONF_POSTAL_CODE]} — {fuel_type.label}"
                )
                return self.async_create_entry(
                    title=title, data=self._data, options={CONF_RADIUS: radius}
                )

        fuel_options = [SelectOptionDict(value=ft.code, label=ft.label) for ft in FuelType]

        schema = vol.Schema(
            {
                vol.Required(CONF_RADIUS, default=POSTAL_ONLY): _radius_selector(),
                vol.Required(CONF_FUEL_TYPE): SelectSelector(
                    SelectSelectorConfig(
                        options=fuel_options,
                        mode=SelectSelectorMode.DROPDOWN,
                    )
                ),
            }
        )

        return self.async_show_form(
            step_id="fuel_type",
            data_schema=self.add_suggested_values_to_schema(schema, user_input),
            errors=errors,
        )


class CarbuOptionsFlow(OptionsFlow):
    """Manage price sensor settings."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Configure the search area and price history."""
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        options = self.config_entry.options
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_RADIUS, default=options.get(CONF_RADIUS, POSTAL_ONLY)
                    ): _radius_selector(),
                    vol.Required(
                        CONF_STATISTICS, default=options.get(CONF_STATISTICS, False)
                    ): BooleanSelector(),
                }
            ),
        )
