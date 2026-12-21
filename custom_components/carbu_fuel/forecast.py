"""Parse Carbu maximum-price forecasts from ECharts and legacy charts."""

from __future__ import annotations

import json
import math
import re
from datetime import datetime, timedelta

from .models import FuelPrediction


def parse_prediction_html(html: str) -> FuelPrediction:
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
        raise ValueError(msg)

    categories = [
        item.strip().strip("'\"") for item in categories_match.group(1).split(",") if item.strip()
    ]
    values = _parse_series_float_values(series_match.group(1))

    return _prediction_from_categories_and_values(categories, values)


def _prediction_from_categories_and_values(
    categories: list[str], values: list[float | None]
) -> FuelPrediction:
    """Build prediction data from chart categories and the max-price forecast series."""
    if "+1" not in categories or "+5" not in categories:
        msg = "Missing +1 or +5 marker in forecast page"
        raise ValueError(msg)

    plus_one_index = categories.index("+1")
    forecast_index = categories.index("+5")
    if plus_one_index == 0 or forecast_index <= plus_one_index or forecast_index >= len(values):
        msg = "Prediction series does not contain enough data points"
        raise ValueError(msg)

    baseline_price = values[plus_one_index - 1]
    predicted_price = values[forecast_index]

    if (
        baseline_price is None
        or predicted_price is None
        or not math.isfinite(baseline_price)
        or not math.isfinite(predicted_price)
        or min(baseline_price, predicted_price) <= 0
    ):
        msg = "Prediction contains invalid price values"
        raise ValueError(msg)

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
    decoder = json.JSONDecoder()
    categories: list[str] | None
    values: list[float | None] | None
    prediction = None
    selected: list[float | None] = []
    for block in re.split(r"\bvar\s+option\s*=\s*", html)[1:]:
        try:
            option, _ = decoder.raw_decode(block)
        except json.JSONDecodeError:
            chart = _echarts_chart_data_from_text(block.partition("</script>")[0])
            if chart is None:
                continue
            categories, values = chart
        else:
            if not isinstance(option, dict):
                continue
            categories = _echarts_categories(option)
            values = _echarts_prediction_values(option)
            if categories is None or values is None:
                continue

        if "+1" not in categories:
            continue
        candidate = _prediction_from_categories_and_values(categories, values)
        window = values[categories.index("+1") - 1 : categories.index("+5") + 1]
        if prediction is not None:
            if prediction.baseline_date != candidate.baseline_date:
                raise ValueError("Conflicting maximum-price forecasts")
            if _is_rounded_copy(window, selected):
                continue
            if not _is_rounded_copy(selected, window):
                raise ValueError("Conflicting maximum-price forecasts")
        selected = window
        prediction = candidate
    return prediction


def _is_rounded_copy(rounded: list[float | None], precise: list[float | None]) -> bool:
    """Carbu displays the same forecast in whole and fractional euros per 1000 L."""
    if len(rounded) != len(precise):
        return False
    for shown, actual in zip(rounded, precise, strict=True):
        if shown == actual:
            continue
        if (
            shown is None
            or actual is None
            or shown <= 20
            or not shown.is_integer()
            or not math.isclose(shown, actual, rel_tol=0, abs_tol=0.5)
        ):
            return False
    return True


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


def _parse_series_float_values(raw_series: str) -> list[float | None]:
    """Preserve missing data points so category indices stay aligned."""
    return [_safe_float_or_none(token) for token in raw_series.split(",")]


def _add_days_to_date_str(date_str: str, days: int) -> str:
    """Add days to a date string in common carbu formats."""
    for date_format in ("%d/%m/%Y", "%d/%m/%y"):
        try:
            date_value = datetime.strptime(date_str, date_format)
            return (date_value + timedelta(days=days)).strftime("%d/%m/%Y")
        except ValueError:
            continue

    raise ValueError("Invalid forecast baseline date")
