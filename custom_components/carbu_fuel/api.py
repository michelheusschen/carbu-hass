"""Async API client for carbu.com fuel price scraping."""

from __future__ import annotations

import asyncio
import json
import logging
import math
import re
from datetime import datetime, timedelta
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
    ) -> list[FuelStation]:
        """Fetch fuel stations with prices for a location and fuel type.

        Scrapes the carbu.com station listing page for BE/FR/LU.

        Args:
            town: Town name (as returned by carbu.com location search).
            postal_code: Postal code.
            location_id: Carbu.com location ID (e.g. "BE_bf_279").
            fuel_type: The fuel type to query.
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
            self._parse_stations_html, text, fuel_type, postal_code, country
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

        return self._parse_prediction_html(text)

    def _parse_stations_html(
        self, html: str, fuel_type: FuelType, postal_code: str, country: str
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
                station = self._parse_single_station(content, fuel_type, postal_code, country)
                if station is not None:
                    stations.append(station)

        stations.sort(key=lambda station: station.distance_km)

        return stations

    def _parse_prediction_html(self, html: str) -> FuelPrediction:
        """Parse prediction chart HTML into a FuelPrediction object."""
        echarts_prediction = _parse_echarts_prediction_html(html)
        if echarts_prediction is not None:
            return echarts_prediction

        categories_match = re.search(r"categories:\s*\[(.*?)\]", html, re.S)
        series_match = re.search(
            r"name:\s*'Maximum prijs\s*\(Voorspellingen\)'.*?data:\s*\[(.*?)\]",
            html,
            re.S,
        )

        if categories_match is None or series_match is None:
            msg = "Prediction series not found in forecast page"
            raise CarbuApiParseError(msg)

        categories = [
            item.strip().strip("'\"")
            for item in categories_match.group(1).split(",")
            if item.strip()
        ]
        values = _parse_series_float_values(series_match.group(1))

        return _prediction_from_categories_and_values(categories, values)

    def _parse_single_station(
        self,
        content: Tag,
        fuel_type: FuelType,
        postal_code: str,
        country: str,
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
        distance = _safe_float(attr("distance"))

        brand = _extract_brand_from_url(url)

        raw_address = attr("address")
        address_parts = re.split(r"<br\s*/?>", raw_address, flags=re.I)
        address = ", ".join(part.strip() for part in address_parts if part.strip())

        # Extract postal code from address (second part: "1651 Lot")
        station_postal = postal_code
        if len(address_parts) > 1:
            second_part = address_parts[1].strip()
            postal_match = re.match(r"(\d+)", second_part)
            if postal_match:
                station_postal = postal_match.group(1)

        if station_postal != postal_code:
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
            distance_km=round(distance, 2),
            url=url,
            logo_url=logo_url,
            date=date,
            country=country,
        )


def _prediction_from_categories_and_values(
    categories: list[str], values: list[float | None]
) -> FuelPrediction:
    """Build prediction data from chart categories and the max-price forecast series."""
    categories = [str(category) for category in categories]

    if "+1" not in categories:
        msg = "Prediction marker '+1' not found in forecast page"
        raise CarbuApiParseError(msg)

    plus_one_index = categories.index("+1")
    if plus_one_index == 0 or plus_one_index + 4 >= len(values):
        msg = "Prediction series does not contain enough data points"
        raise CarbuApiParseError(msg)

    baseline_price = values[plus_one_index - 1]
    predicted_price = values[plus_one_index + 4]

    if baseline_price is None or predicted_price is None or baseline_price <= 0:
        msg = "Prediction contains invalid price values"
        raise CarbuApiParseError(msg)

    baseline_date = categories[plus_one_index - 1]
    forecast_date = _add_days_to_date_str(baseline_date, days=5)
    trend_percent = round(((predicted_price - baseline_price) / baseline_price) * 100, 3)

    return FuelPrediction(
        trend_percent=trend_percent,
        baseline_date=baseline_date,
        forecast_date=forecast_date,
        baseline_price=round(_normalize_prediction_price(baseline_price), 3),
        predicted_price=round(_normalize_prediction_price(predicted_price), 3),
    )


def _parse_echarts_prediction_html(html: str) -> FuelPrediction | None:
    """Parse Carbu's ECharts prediction object if present."""
    candidates: list[tuple[int, list[str], list[float | None]]] = []

    for option_text in _extract_echarts_option_texts(html):
        chart_data = _echarts_chart_data_from_json(option_text)
        if chart_data is None:
            chart_data = _echarts_chart_data_from_text(option_text)
        if chart_data is None:
            continue

        categories, values = chart_data
        precision_score = sum(
            1 for value in values if value is not None and not float(value).is_integer()
        )
        candidates.append((precision_score, categories, values))

    if not candidates:
        return None

    _score, categories, values = max(candidates, key=lambda candidate: candidate[0])
    return _prediction_from_categories_and_values(categories, values)


def _extract_echarts_option_texts(html: str) -> list[str]:
    """Extract ECharts option object text from the forecast page."""
    options: list[str] = []

    for match in re.finditer(r"var\s+option\s*=", html):
        start = html.find("{", match.end())
        if start == -1:
            continue

        end = _find_balanced_object_end(html, start)
        if end is None:
            continue

        options.append(html[start : end + 1])

    return options


def _find_balanced_object_end(text: str, start: int) -> int | None:
    """Return the end offset of a JavaScript object literal with JSON-like strings."""
    depth = 0
    quote: str | None = None
    escaped = False

    for index in range(start, len(text)):
        char = text[index]

        if escaped:
            escaped = False
            continue

        if quote is not None:
            if char == "\\":
                escaped = True
            elif char == quote:
                quote = None
            continue

        if char in {"'", '"'}:
            quote = char
            continue

        if char == "{":
            depth += 1
            continue

        if char == "}":
            depth -= 1
            if depth == 0:
                return index

    return None


def _echarts_chart_data_from_json(option_text: str) -> tuple[list[str], list[float | None]] | None:
    """Return chart categories and forecast values from valid JSON option text."""
    try:
        option = json.loads(option_text)
    except json.JSONDecodeError:
        return None

    if not isinstance(option, dict):
        return None

    categories = _echarts_categories(option)
    values = _echarts_prediction_values(option)
    if categories is None or values is None:
        return None

    return categories, values


def _echarts_chart_data_from_text(option_text: str) -> tuple[list[str], list[float | None]] | None:
    """Return chart categories and forecast values from JavaScript option text."""
    categories_match = re.search(r'"xAxis"\s*:\s*\{.*?"data"\s*:\s*\[(.*?)\]', option_text, re.S)
    series_match = re.search(
        r'"name"\s*:\s*"Maximum prijs\s*\(Voorspellingen\)".*?"data"\s*:\s*\[(.*?)\]',
        option_text,
        re.S,
    )

    if categories_match is None or series_match is None:
        return None

    categories = [
        item.strip().strip("'\"") for item in categories_match.group(1).split(",") if item.strip()
    ]
    values = _parse_series_float_values(series_match.group(1))

    return categories, values


def _echarts_categories(option: dict) -> list[str] | None:
    """Return category labels from an ECharts option object."""
    x_axis = option.get("xAxis")
    if isinstance(x_axis, list):
        x_axis = x_axis[0] if x_axis else None

    if not isinstance(x_axis, dict):
        return None

    data = x_axis.get("data")
    if not isinstance(data, list):
        return None

    return [str(item) for item in data]


def _echarts_prediction_values(option: dict) -> list[float | None] | None:
    """Return the Maximum prijs forecast series from an ECharts option object."""
    series_items = option.get("series")
    if not isinstance(series_items, list):
        return None

    for series in series_items:
        if not isinstance(series, dict):
            continue

        name = " ".join(str(series.get("name", "")).split())
        if name != "Maximum prijs (Voorspellingen)":
            continue

        raw_values = series.get("data")
        if not isinstance(raw_values, list):
            return None

        return [_coerce_chart_value(value) for value in raw_values]

    return None


def _coerce_chart_value(value: object) -> float | None:
    """Coerce a chart data point into a float if possible."""
    if value is None:
        return None

    if isinstance(value, int | float):
        return float(value)

    if isinstance(value, str):
        return _safe_float_or_none(value)

    if isinstance(value, dict):
        return _coerce_chart_value(value.get("value"))

    if isinstance(value, list) and value:
        return _coerce_chart_value(value[-1])

    return None


def _safe_float_or_none(value: str) -> float | None:
    """Convert a string to float, returning None for non-numeric chart values."""
    cleaned = value.strip()
    if not cleaned or cleaned.lower() == "null":
        return None

    try:
        return float(cleaned)
    except ValueError:
        return None


def _normalize_prediction_price(value: float) -> float:
    """Convert Carbu's Euro/1000L chart values to Euro/L for attributes."""
    if abs(value) > 20:
        return value / 1000
    return value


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


def _parse_series_float_values(raw_series: str) -> list[float | None]:
    """Parse a comma-separated JavaScript number list into floats/None."""
    values: list[float | None] = []

    for token in raw_series.split(","):
        cleaned = token.strip()
        if not cleaned:
            continue

        if cleaned.lower() == "null":
            values.append(None)
            continue

        try:
            values.append(float(cleaned))
        except ValueError:
            values.append(None)

    return values


def _add_days_to_date_str(date_str: str, days: int) -> str:
    """Add days to a date string in common carbu formats, else return input."""
    for date_format in ("%d/%m/%Y", "%d/%m/%y"):
        try:
            date_value = datetime.strptime(date_str, date_format)
            return (date_value + timedelta(days=days)).strftime("%d/%m/%Y")
        except ValueError:
            continue

    return date_str
