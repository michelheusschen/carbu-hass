"""Tests for the Carbu API client."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from custom_components.carbu_fuel.api import (
    CarbuApiClient,
    CarbuApiConnectionError,
    CarbuApiParseError,
    CarbuNoStationsError,
)
from custom_components.carbu_fuel.const import FuelType


class _MockResponse:
    """Minimal async context manager for mocked aiohttp responses."""

    def __init__(self, status: int, body: str) -> None:
        self.status = status
        self._body = body

    async def __aenter__(self) -> _MockResponse:
        return self

    async def __aexit__(self, *_args: object) -> None:
        return None

    async def text(self) -> str:
        return self._body


class TestGetText:
    """Tests for CarbuApiClient._get_text."""

    async def test_successful_request_returns_text(self, mock_session) -> None:
        """Test successful request path without patching internal aiohttp usage."""
        mock_session.get.return_value = _MockResponse(200, "ok")
        client = CarbuApiClient(mock_session)

        text = await client._get_text("https://example.invalid")

        assert text == "ok"


class TestGetLocations:
    """Tests for CarbuApiClient.get_locations."""

    async def test_returns_matching_locations(
        self, api_client: CarbuApiClient, sample_location_api_response: str
    ) -> None:
        """Test that locations matching postal code and country are returned."""
        with patch.object(api_client, "_get_text", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = sample_location_api_response

            locations = await api_client.get_locations("1831", "BE")

            assert len(locations) == 1
            assert locations[0].location_id == "BE_bf_279"
            assert locations[0].name == "Diegem"
            assert locations[0].parent_name == "Machelen"
            assert locations[0].country == "BE"
            assert locations[0].postal_code == "1831"
            assert locations[0].latitude == pytest.approx(50.892365)
            assert locations[0].longitude == pytest.approx(4.446127)

    async def test_filters_by_country(
        self, api_client: CarbuApiClient, sample_location_api_response: str
    ) -> None:
        """Test that only locations from the requested country are returned."""
        with patch.object(api_client, "_get_text", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = sample_location_api_response

            locations = await api_client.get_locations("1831", "LU")

            assert len(locations) == 1
            assert locations[0].location_id == "LU_lx_3287"
            assert locations[0].country == "LU"

    async def test_returns_empty_for_no_match(
        self, api_client: CarbuApiClient, sample_location_api_response: str
    ) -> None:
        """Test that an empty list is returned if no postal code matches."""
        with patch.object(api_client, "_get_text", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = sample_location_api_response

            locations = await api_client.get_locations("9999", "BE")
            assert locations == []

    async def test_connection_error_propagates(self, api_client: CarbuApiClient) -> None:
        """Test that connection errors from the HTTP request propagate."""
        with patch.object(api_client, "_get_text", new_callable=AsyncMock) as mock_get:
            mock_get.side_effect = CarbuApiConnectionError("timeout")

            with pytest.raises(CarbuApiConnectionError):
                await api_client.get_locations("1831", "BE")

    async def test_invalid_json_raises_parse_error(self, api_client: CarbuApiClient) -> None:
        """Test that invalid JSON raises CarbuApiParseError."""
        with patch.object(api_client, "_get_text", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = "not valid json{{"

            with pytest.raises(CarbuApiParseError):
                await api_client.get_locations("1831", "BE")


class TestGetFuelStations:
    """Tests for CarbuApiClient.get_fuel_stations."""

    async def test_station_fields_are_correct(
        self, api_client: CarbuApiClient, sample_stations_html: str
    ) -> None:
        """Test that individual station fields are correctly parsed."""
        with patch.object(api_client, "_get_text", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = sample_stations_html

            stations = await api_client.get_fuel_stations(
                town="Diegem",
                postal_code="1831",
                location_id="BE_bf_279",
                fuel_type=FuelType.DIESEL_B7,
            )
            assert len(stations) == 1

            station = stations[0]
            assert station.station_id == "12345"
            assert station.name == "Shell Diegem"
            assert station.brand == "Shell"
            assert station.price == 1.649
            assert station.fuel_name == "Diesel (B7)"
            assert station.distance_km == 0.5
            assert station.latitude == pytest.approx(50.893, abs=0.001)
            assert station.city == "Diegem"
            assert station.date == "16/04/26"

    async def test_preserves_stations_without_price(
        self, api_client: CarbuApiClient, sample_stations_html: str
    ) -> None:
        """An empty price does not mean the station disappeared."""
        with patch.object(api_client, "_get_text", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = sample_stations_html.replace("1930 Zaventem", "1831 Zaventem")

            stations = await api_client.get_fuel_stations(
                town="Diegem",
                postal_code="1831",
                location_id="BE_bf_279",
                fuel_type=FuelType.DIESEL_B7,
            )

            assert {s.station_id: s.price for s in stations} == {"12345": 1.649, "99999": None}

    async def test_connection_error_propagates(self, api_client: CarbuApiClient) -> None:
        """Test that connection errors are propagated."""
        with patch.object(api_client, "_get_text", new_callable=AsyncMock) as mock_get:
            mock_get.side_effect = CarbuApiConnectionError("timeout")

            with pytest.raises(CarbuApiConnectionError):
                await api_client.get_fuel_stations(
                    town="Diegem",
                    postal_code="1831",
                    location_id="BE_bf_279",
                    fuel_type=FuelType.DIESEL_B7,
                )

    async def test_advertisement_grid(self, api_client, sample_stations_html):
        banner = """
        <div class="stations-grid row"><div class="col-xs-12">
          <div class="stationItem panel"><div class="pdpads Lead">Heating oil</div></div>
        </div></div>"""
        with patch.object(api_client, "_get_text", return_value=banner + sample_stations_html):
            stations = await api_client.get_fuel_stations(
                "Diegem", "1831", "BE", FuelType.DIESEL_B7
            )
            assert [station.station_id for station in stations] == ["12345"]
        with patch.object(api_client, "_get_text", return_value=banner):
            with pytest.raises(CarbuApiParseError):
                await api_client.get_fuel_stations("Diegem", "1831", "BE", FuelType.DIESEL_B7)

    async def test_explicit_no_results(self, api_client):
        page = (
            "<b>Voor dit type brandstof of tankkaart konden wij "
            "geen tankstations vinden in deze regio.</b>"
        )
        with patch.object(api_client, "_get_text", return_value=page):
            with pytest.raises(CarbuNoStationsError):
                await api_client.get_fuel_stations("Diegem", "1831", "BE", FuelType.SUPER98_E10)

    async def test_missing_listing_raises(self, api_client: CarbuApiClient) -> None:
        with patch.object(api_client, "_get_text", return_value="<html></html>"):
            with pytest.raises(CarbuApiParseError):
                await api_client.get_fuel_stations(
                    "Diegem", "1831", "BE_bf_279", FuelType.DIESEL_B7
                )

    async def test_town_is_url_encoded_in_station_request(
        self, api_client: CarbuApiClient, sample_stations_html: str
    ) -> None:
        """Test that town names are URL-encoded in station requests."""
        with patch.object(api_client, "_get_text", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = sample_stations_html

            await api_client.get_fuel_stations(
                town="L'Hay les Roses",
                postal_code="94240",
                location_id="FR_11_94_942_9401_94038",
                fuel_type=FuelType.DIESEL_B7,
            )

            called_url = mock_get.call_args.args[0]
            assert "/L%27Hay%20les%20Roses/" in called_url

    async def test_excludes_regional_section_stations(self, api_client: CarbuApiClient) -> None:
        """Test that stations outside requested postal code are excluded."""
        html = """
        <html>
          <body>
            <div class="stations-grid row">
              <div class="station-content col-xs-12">
                <div id="item_100"
                     data-lat="50.95"
                     data-lng="5.69"
                     data-id="100"
                     data-name="Local Station"
                     data-fuelname="Super 95 (E10)"
                     data-price="1.740"
                     data-distance="1.2"
                     data-link="https://carbu.com/station/local/3630/100"
                     data-address="Main Street 1<br/>3630 Maasmechelen"
                     class="stationItem panel panel-default"></div>
                <a class="discreteLink" href="#">
                  <span itemprop="locality">Maasmechelen</span>
                </a>
                <span>Update-datum: 18/04/26</span>
              </div>
            </div>
            <h2 class="h2-station-services">In de regio van Maasmechelen</h2>
            <div class="stations-grid row">
              <div class="station-content col-xs-12">
                <div id="item_200"
                     data-lat="50.93"
                     data-lng="5.68"
                     data-id="200"
                     data-name="Regional Station"
                     data-fuelname="Super 95 (E10)"
                     data-price="1.799"
                     data-distance="7.5"
                     data-link="https://carbu.com/station/regional/3621/200"
                     data-address="Region Road 10<br/>3621 Rekem"
                     class="stationItem panel panel-default"></div>
                <a class="discreteLink" href="#">
                  <span itemprop="locality">Rekem</span>
                </a>
                <span>Update-datum: 18/04/26</span>
              </div>
            </div>
          </body>
        </html>
        """

        with patch.object(api_client, "_get_text", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = html

            stations = await api_client.get_fuel_stations(
                town="Maasmechelen",
                postal_code="3630",
                location_id="BE_li_642",
                fuel_type=FuelType.SUPER95_E10,
            )

            assert len(stations) == 1
            assert stations[0].station_id == "100"

    async def test_stations_are_sorted_by_distance(self, api_client: CarbuApiClient) -> None:
        """Test that parsed stations are returned sorted by distance."""
        html = """
        <html>
          <body>
            <div class="stations-grid row">
              <div class="station-content col-xs-12">
                <div id="item_far"
                     data-lat="50.9"
                     data-lng="5.6"
                     data-id="far"
                     data-name="Far Station"
                     data-fuelname="Diesel (B7)"
                     data-price="1.800"
                     data-distance="8.1"
                     data-link="https://carbu.com/station/far/3630/1"
                     data-address="Far Road 1<br/>3630 Maasmechelen"
                     class="stationItem panel panel-default"></div>
                <a class="discreteLink" href="#">
                  <span itemprop="locality">Maasmechelen</span>
                </a>
                <span>Update-datum: 18/04/26</span>
              </div>
              <div class="station-content col-xs-12">
                <div id="item_near"
                     data-lat="50.95"
                     data-lng="5.69"
                     data-id="near"
                     data-name="Near Station"
                     data-fuelname="Diesel (B7)"
                     data-price="1.700"
                     data-distance="1.3"
                     data-link="https://carbu.com/station/near/3630/2"
                     data-address="Near Road 2<br/>3630 Maasmechelen"
                     class="stationItem panel panel-default"></div>
                <a class="discreteLink" href="#">
                  <span itemprop="locality">Maasmechelen</span>
                </a>
                <span>Update-datum: 18/04/26</span>
              </div>
            </div>
          </body>
        </html>
        """

        with patch.object(api_client, "_get_text", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = html

            stations = await api_client.get_fuel_stations(
                town="Maasmechelen",
                postal_code="3630",
                location_id="BE_li_642",
                fuel_type=FuelType.DIESEL_B7,
            )

            assert [station.station_id for station in stations] == ["near", "far"]


class TestGetFuelPrediction:
    """Tests for CarbuApiClient.get_fuel_prediction."""

    async def test_returns_prediction_for_supported_fuel(
        self,
        api_client: CarbuApiClient,
    ) -> None:
        """Test that prediction data is parsed for supported fuel types."""
        html = """
        <html><body>
        <script>
        categories: ['15/04/2026', '16/04/2026', '17/04/2026', '+1', '+2', '+3', '+4', '+5']
        series: [
            {
                name: 'Maximum prijs  (Voorspellingen)',
                data: [1.78, 1.79, 1.80, 1.81, 1.82, 1.83, 1.84, 1.85]
            }
        ]
        });
        </script>
        </body></html>
        """

        with patch.object(api_client, "_get_text", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = html

            prediction = await api_client.get_fuel_prediction(FuelType.DIESEL_B7)

            assert prediction is not None
            assert prediction.baseline_date == "17/04/2026"
            assert prediction.forecast_date == "22/04/2026"
            assert prediction.baseline_price == 1.8
            assert prediction.predicted_price == 1.85
            assert prediction.trend_percent == pytest.approx(2.778, abs=0.001)

    async def test_parses_current_echarts_prediction_page(
        self,
        api_client: CarbuApiClient,
    ) -> None:
        """Test that the current ECharts prediction page format is parsed."""
        html = """
        <html><body>
        <script>
        var option={
            "xAxis":{
                "type":"category",
                "data":["10/05/2026","11/05/2026","+1","+2","+3","+4","+5"]
            },
            "series":[
                {"name":"Maximum prijs","data":[758.579,758.579,null,null,null,null,null]},
                {
                    "name":"Maximum prijs (Voorspellingen)",
                    "data":[null,758.579,758.579,758.579,758.579,770.966,770.966]
                }
            ]
        };
        option.series[0].markArea={};
        </script>
        </body></html>
        """

        with patch.object(api_client, "_get_text", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = html

            prediction = await api_client.get_fuel_prediction(FuelType.SUPER95_E10)

            assert prediction is not None
            assert prediction.baseline_date == "11/05/2026"
            assert prediction.forecast_date == "16/05/2026"
            assert prediction.baseline_price == 0.759
            assert prediction.predicted_price == 0.771
            assert prediction.trend_percent == pytest.approx(1.633, abs=0.001)

    async def test_returns_none_for_unsupported_fuel(
        self,
        api_client: CarbuApiClient,
    ) -> None:
        """Test that unsupported fuels return no prediction."""
        with patch.object(api_client, "_get_text", new_callable=AsyncMock) as mock_get:
            prediction = await api_client.get_fuel_prediction(FuelType.SUPER98_E5)

            assert prediction is None
            mock_get.assert_not_called()

    async def test_invalid_prediction_html_raises_parse_error(
        self,
        api_client: CarbuApiClient,
    ) -> None:
        """Test that malformed prediction HTML raises CarbuApiParseError."""
        with patch.object(api_client, "_get_text", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = "<html><body>No chart here</body></html>"

            with pytest.raises(CarbuApiParseError):
                await api_client.get_fuel_prediction(FuelType.SUPER95_E10)


@pytest.mark.parametrize(
    "body",
    [
        "null",
        '{"error":"offline"}',
        "[null]",
        '[{"c":"BE","pc":"1831","id":"a","n":"b","lat":null}]',
    ],
)
async def test_bad_locations(api_client, body):
    with patch.object(api_client, "_get_text", return_value=body):
        with pytest.raises(CarbuApiParseError):
            await api_client.get_locations("1831", "BE")


@pytest.mark.parametrize("price", ["0", "-1", "nan", "inf", "invalid"])
async def test_bad_price(api_client, sample_stations_html, price):
    page = sample_stations_html.replace('data-price="1.649"', f'data-price="{price}"')
    with patch.object(api_client, "_get_text", return_value=page):
        (station,) = await api_client.get_fuel_stations(
            "Diegem", "1831", "BE_bf_279", FuelType.DIESEL_B7
        )
        assert station.station_id == "12345"
        assert station.price is None


@pytest.mark.parametrize("country", ["FR", "LU"])
async def test_country_fallback(api_client, sample_stations_html, country):
    page = sample_stations_html.replace("/belgie/", "/").replace("Update-datum:", "Mise à jour :")
    with patch.object(api_client, "_get_text", return_value=page):
        (station,) = await api_client.get_fuel_stations(
            "Test", "1831", "test", FuelType.DIESEL_B7, country
        )
        assert station.country == country
        assert station.date == "16/04/26"


async def test_missing_station_id(api_client, sample_stations_html):
    page = sample_stations_html.replace('data-id="12345"', "")
    with patch.object(api_client, "_get_text", return_value=page):
        with pytest.raises(CarbuApiParseError):
            await api_client.get_fuel_stations("Diegem", "1831", "BE_bf_279", FuelType.DIESEL_B7)


def forecast_chart(price, baseline=1800):
    return f"""var option={{
        "xAxis":{{"data":["17/04/2026","+1","+2","+3","+4","+5"]}},
        "series":[{{"name":"Maximum prijs (Voorspellingen)",
        "data":[{baseline},null,null,null,null,{price}]}}]
    }};"""


@pytest.mark.parametrize("reverse", [False, True])
async def test_rounded_duplicate_forecast(api_client, reverse):
    charts = [forecast_chart(630, 608), forecast_chart(629.593, 608.361)]
    if reverse:
        charts.reverse()
    with patch.object(api_client, "_get_text", return_value="".join(charts)):
        prediction = await api_client.get_fuel_prediction(FuelType.SUPER95_E10)
    assert prediction.trend_percent == 3.49


@pytest.mark.parametrize(
    "other",
    [
        forecast_chart(1820.5),
        forecast_chart(1810.2).replace("17/04", "18/04"),
        forecast_chart(1810.2) + forecast_chart(1810.4),
    ],
)
async def test_conflicting_charts(api_client, other):
    page = forecast_chart(1810) + other
    with patch.object(api_client, "_get_text", return_value=page):
        with pytest.raises(CarbuApiParseError, match="Conflicting"):
            await api_client.get_fuel_prediction(FuelType.DIESEL_B7)


async def test_js_option_with_formatter(api_client):
    page = forecast_chart(1810).replace('"series"', '"formatter":function(){}, "series"')
    with patch.object(api_client, "_get_text", return_value=page):
        prediction = await api_client.get_fuel_prediction(FuelType.DIESEL_B7)
    assert prediction.predicted_price == 1.81
    assert prediction.forecast_date == "22/04/2026"


async def test_mixed_station_rows(api_client, sample_stations_html):
    page = sample_stations_html.replace("station-content", "new-row", 1)
    with patch.object(api_client, "_get_text", return_value=page):
        with pytest.raises(CarbuApiParseError):
            await api_client.get_fuel_stations("Lot", "1651", "BE_test", FuelType.DIESEL_B7)


@pytest.mark.parametrize("radius", [5, 10])
async def test_radius_uses_unrounded_distance(api_client, sample_stations_html, radius):
    page = sample_stations_html.replace(
        'data-distance="5.5299623109514"', f'data-distance="{radius}"'
    ).replace('data-distance="0.5"', f'data-distance="{radius}.001"')
    with patch.object(api_client, "_get_text", return_value=page) as fetch:
        stations = await api_client.get_fuel_stations(
            "Diegem", "1831", "BE", FuelType.DIESEL_B7, radius_km=radius
        )
    fetch.assert_awaited_once()
    assert [s.postal_code for s in stations] == ["1830", "1930", "1651"]


@pytest.mark.parametrize("distance", ["", "nan", "-1", "unknown"])
async def test_invalid_radius_distance_rejects_listing(api_client, sample_stations_html, distance):
    page = sample_stations_html.replace('data-distance="0.5"', f'data-distance="{distance}"')
    with patch.object(api_client, "_get_text", return_value=page):
        with pytest.raises(CarbuApiParseError, match="distance"):
            await api_client.get_fuel_stations(
                "Diegem", "1831", "BE", FuelType.DIESEL_B7, radius_km=5
            )
