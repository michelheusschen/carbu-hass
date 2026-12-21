"""Async API client for carbu.com fuel price scraping."""

from __future__ import annotations

import asyncio
import json
import logging
import math
import re
from urllib.parse import quote

import aiohttp
from bs4 import BeautifulSoup, Tag

from .const import (
    CARBU_LOCATION_URL,
    CARBU_LOGO_CDN,
    CARBU_PREDICTION_URL_TEMPLATE,
    CARBU_STATIONS_URL_TEMPLATE,
    USER_AGENT,
    FuelType,
)
from .forecast import parse_prediction_html
from .models import FuelPrediction, FuelStation, Location

_LOGGER = logging.getLogger(__name__)


class CarbuApiError(Exception):
    """Base exception for Carbu API errors."""


class CarbuApiConnectionError(CarbuApiError):
    """Exception for connection errors."""


class CarbuApiParseError(CarbuApiError):
    """Exception for parsing errors."""


class CarbuNoStationsError(CarbuApiError):
    """Carbu explicitly reports no stations for this search."""


class CarbuApiClient:
    """Async client for carbu.com scraping.

    This client is fully separated from Home Assistant code.
    It uses aiohttp for HTTP requests and BeautifulSoup for HTML parsing.
    """

    def __init__(self, session: aiohttp.ClientSession) -> None:
        """Initialize the API client."""
        self._session = session

    async def _get_text(self, url: str, *, params: dict[str, str] | None = None) -> str:
        """Fetch a page as text."""
        headers = {
            "User-Agent": USER_AGENT,
        }

        try:
            async with self._session.get(
                url, params=params, headers=headers, timeout=aiohttp.ClientTimeout(total=30)
            ) as response:
                if response.status != 200:
                    msg = f"HTTP {response.status} from {url}"
                    raise CarbuApiConnectionError(msg)
                return await response.text()
        except (TimeoutError, aiohttp.ClientError) as err:
            msg = f"Error connecting to {url}"
            raise CarbuApiConnectionError(msg) from err

    async def get_locations(self, postal_code: str, country: str) -> list[Location]:
        """Fetch locations matching a postal code from carbu.com.

        Args:
            postal_code: The postal code to search for.
            country: The country code (BE, FR, LU).

        Returns:
            List of matching Location objects.

        Raises:
            CarbuApiConnectionError: On HTTP/network errors.
            CarbuApiParseError: On JSON parsing errors.

        """
        text = await self._get_text(
            CARBU_LOCATION_URL, params={"location": postal_code, "SHRT": "1"}
        )
        try:
            rows = json.loads(text)
            if not isinstance(rows, list):
                raise ValueError("Expected a list of locations")
            locations = []
            for item in rows:
                if not isinstance(item, dict) or not isinstance(item.get("c"), str):
                    raise ValueError("Invalid location")
                if item["c"].upper() != country.upper() or str(item.get("pc")) != postal_code:
                    continue
                if not all(isinstance(item.get(k), str) and item[k].strip() for k in ("id", "n")):
                    raise ValueError("Invalid location identity")
                locations.append(Location.from_api_dict(item))
            return locations
        except (ValueError, TypeError, OverflowError) as err:
            raise CarbuApiParseError("Invalid location response") from err

    async def get_fuel_stations(
        self,
        town: str,
        postal_code: str,
        location_id: str,
        fuel_type: FuelType,
        country: str = "BE",
        radius_km: int = 0,
    ) -> list[FuelStation]:
        """Fetch fuel stations with prices for a location and fuel type.

        Scrapes the carbu.com station listing page for BE/FR/LU.

        Args:
            town: Town name (as returned by carbu.com location search).
            postal_code: Postal code.
            location_id: Carbu.com location ID (e.g. "BE_bf_279").
            fuel_type: The fuel type to query.
            radius_km: Maximum distance from the town, or zero for postal code only.
            country: Fallback country for station links without a market.

        Returns:
            List of FuelStation objects sorted by distance.

        Raises:
            CarbuApiConnectionError: On HTTP/network errors.
            CarbuApiParseError: On HTML parsing errors.

        """
        town_path = quote(town, safe="")
        postal_code_path = quote(postal_code, safe="")
        location_id_path = quote(location_id, safe="")
        url = (
            f"{CARBU_STATIONS_URL_TEMPLATE}/{fuel_type.code}/"
            f"{town_path}/{postal_code_path}/{location_id_path}"
        )
        _LOGGER.debug("Fetching fuel stations from %s", url)
        text = await self._get_text(url)

        return await asyncio.to_thread(
            self._parse_stations_html, text, fuel_type, postal_code, country, radius_km
        )

    async def get_fuel_prediction(self, fuel_type: FuelType) -> FuelPrediction | None:
        """Fetch market-level fuel trend prediction for a supported fuel type.

        Returns None when the selected fuel has no available prediction source.
        """
        prediction_code = fuel_type.prediction_code
        if prediction_code is None:
            return None

        url = CARBU_PREDICTION_URL_TEMPLATE.format(prediction_code=quote(prediction_code, safe=""))
        _LOGGER.debug("Fetching fuel prediction from %s", url)
        text = await self._get_text(url)

        try:
            return await asyncio.to_thread(parse_prediction_html, text)
        except (ValueError, OverflowError) as err:
            raise CarbuApiParseError(str(err)) from err

    def _parse_stations_html(
        self, html: str, fuel_type: FuelType, postal_code: str, country: str, radius_km: int
    ) -> list[FuelStation]:
        """Parse the carbu.com station listing HTML into FuelStation objects."""
        soup = BeautifulSoup(html, "html.parser")
        stations: list[FuelStation] = []

        # Carbu also wraps heating-oil promotions in station grids.
        for banner in soup.select("div.stations-grid .stationItem > .pdpads"):
            grid = banner.find_parent("div", class_="stations-grid")
            if grid and not grid.select_one(
                ".station-content, [id^=item_], [data-id], [data-price]"
            ):
                grid.decompose()

        grids = soup.select("div.stations-grid")
        if not grids:
            if "geen tankstations vinden in deze regio" in soup.get_text(" ", strip=True).lower():
                raise CarbuNoStationsError("No matching stations in this area")
            raise CarbuApiParseError("Station listing not found")
        for grid in grids:
            rows = grid.select("div.station-content")
            records = grid.select("[id^=item_], [data-id][data-price], .stationItem")
            if len(records) != len(rows):
                raise CarbuApiParseError("Station records do not match listing rows")
            if not rows and (grid.find() is not None or grid.get_text(strip=True)):
                raise CarbuApiParseError("Unrecognized station listing")
            for content in rows:
                station = self._parse_single_station(
                    content, fuel_type, postal_code, country, radius_km
                )
                if station is not None:
                    stations.append(station)

        stations.sort(key=lambda station: station.distance_km)

        return stations

    def _parse_single_station(
        self,
        content: Tag,
        fuel_type: FuelType,
        postal_code: str,
        country: str,
        radius_km: int,
    ) -> FuelStation | None:
        """Parse a single station-content div into a FuelStation."""
        station_elem = content.select_one("div[id^=item_]")
        if station_elem is None:
            raise CarbuApiParseError("Missing station details")

        def attr(key: str) -> str:
            value = station_elem.get(f"data-{key}")
            return value.strip() if isinstance(value, str) else ""

        station_id = attr("id")
        if not station_id:
            raise CarbuApiParseError("Missing station ID")
        price = round(_safe_float(attr("price")), 3)

        name = attr("name")
        fuel_name = attr("fuelname")
        lat = _safe_float(attr("lat"))
        lng = _safe_float(attr("lng"))
        url = attr("link")
        logo_file = attr("logo")
        logo_url = f"{CARBU_LOGO_CDN}/{logo_file}" if logo_file else ""
        distance = _safe_float(attr("distance"), default=math.nan)
        if not math.isfinite(distance) or distance < 0:
            if radius_km:
                raise CarbuApiParseError("Invalid station distance for radius search")
            distance = 0.0
        if radius_km and distance > radius_km:
            return None

        brand = _extract_brand_from_url(url)

        raw_address = attr("address")
        address_parts = re.split(r"<br\s*/?>", raw_address, flags=re.I)
        address = ", ".join(part.strip() for part in address_parts if part.strip())

        # Extract postal code from address (second part: "1651 Lot")
        station_postal = "" if radius_km else postal_code
        if len(address_parts) > 1:
            second_part = address_parts[1].strip()
            postal_match = re.match(r"(\d+)", second_part)
            if postal_match:
                station_postal = postal_match.group(1)

        if not radius_km and station_postal != postal_code:
            return None

        locality = content.select_one("a.discreteLink span[itemprop=locality]")
        city = locality.get_text(strip=True) if locality else ""

        date = ""
        date_match = re.search(
            r"(?:Update-datum|Mise à jour)\s*:\s*(\d{2}/\d{2}/\d{2,4})", content.get_text(" ")
        )
        if date_match:
            date = date_match.group(1)

        if "/france/" in url:
            country = "FR"
        elif "/luxembourg/" in url:
            country = "LU"

        return FuelStation(
            station_id=station_id,
            name=name,
            brand=brand,
            fuel_type_code=fuel_type.code,
            fuel_name=fuel_name,
            price=price if math.isfinite(price) and price > 0 else None,
            address=address,
            postal_code=station_postal,
            city=city,
            latitude=lat,
            longitude=lng,
            distance_km=distance,
            url=url,
            logo_url=logo_url,
            date=date,
            country=country,
        )


def _safe_float(value: str, default: float = 0.0) -> float:
    """Safely convert a string to float."""
    try:
        return float(value)
    except (ValueError, TypeError):
        return default


def _extract_brand_from_url(url: str) -> str:
    """Extract the brand name from a carbu.com station URL.

    URLs look like: https://carbu.com/belgie/index.php/station/texaco/lot/1651/21313
    """
    return url.partition("/station/")[2].partition("/")[0].title()
