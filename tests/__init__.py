"""Shared configuration entries for Carbu Fuel tests."""

from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.carbu_fuel.const import DOMAIN


def make_entry(
    location_id="BE_bf_279", fuel="GO", country="BE", version=1, title="Diegem 1831 — Diesel (B7)"
):
    return MockConfigEntry(
        version=version,
        title=title,
        domain=DOMAIN,
        data={
            "country": country,
            "postal_code": "1831",
            "location_id": location_id,
            "town": "Diegem",
            "fuel_type": fuel,
        },
    )
