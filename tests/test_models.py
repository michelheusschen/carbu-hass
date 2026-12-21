"""Tests for the Carbu Fuel data models."""

from __future__ import annotations

import pytest

from custom_components.carbu_fuel.const import FuelType
from custom_components.carbu_fuel.models import Location


class TestLocation:
    """Tests for the Location dataclass."""

    def test_from_api_dict(self) -> None:
        """Test creating a Location from a carbu.com API dict."""
        api_data = {
            "id": "BE_bf_279",
            "n": "Diegem",
            "pn": "Machelen",
            "c": "BE",
            "cn": "Belgique",
            "pc": "1831",
            "lat": "50.892365",
            "lng": "4.446127",
        }

        location = Location.from_api_dict(api_data)

        assert location.location_id == "BE_bf_279"
        assert location.name == "Diegem"
        assert location.parent_name == "Machelen"
        assert location.country == "BE"
        assert location.postal_code == "1831"
        assert location.latitude == pytest.approx(50.892365)
        assert location.longitude == pytest.approx(4.446127)

    def test_from_api_dict_with_missing_fields(self) -> None:
        """Test that missing fields get default values."""
        location = Location.from_api_dict({})

        assert location.location_id == ""
        assert location.name == ""
        assert location.latitude == 0.0


class TestFuelType:
    """Tests for the FuelType enum."""

    @pytest.mark.parametrize("fuel", FuelType)
    def test_from_code(self, fuel: FuelType) -> None:
        assert FuelType.from_code(fuel.code) is fuel

    def test_from_code_unknown_raises(self) -> None:
        with pytest.raises(ValueError, match="Unknown fuel type"):
            FuelType.from_code("UNKNOWN")
