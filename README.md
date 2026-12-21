# Carbu Fuel Prices (Home Assistant Custom Integration)

Home Assistant custom integration that fetches fuel prices from carbu.com for Belgium, France, and Luxembourg.

## Features

- Config flow for country, postal code, town, and fuel type selection.
- Per-station fuel sensors with rich attributes (brand, address, distance, map URL, coordinates, timestamp).
- Native lowest-price sensor per configured entry.
- Market trend prediction sensor for supported fuels in Belgium.
- Optional long-term price statistics (off by default).
- Automatic cleanup of stale station entities and devices.

## Supported Countries

- BE
- FR
- LU

## Supported Fuel Types

- Super 95 (E10)
- Super 98 (E5)
- Super 98 (E10)
- Diesel (B7)
- Diesel (B10)
- Diesel (XTL)
- Diesel+
- LPG
- CNG

## Installation

Requires Home Assistant 2026.2.3 or later.

### Option A: Home Assistant Marketplace or HACS

1. In Marketplace or HACS, add `https://github.com/michelheusschen/carbu-hass` as a custom repository.
2. Choose **Integration** if prompted.
3. Install Carbu Fuel Prices.
4. Restart Home Assistant.

### Option B: Manual

1. Copy `custom_components/carbu_fuel` into your Home Assistant `custom_components` folder.
2. Restart Home Assistant.

## Configuration

1. Go to Settings -> Devices & Services -> Add Integration.
2. Search for **Carbu Fuel Prices**.
3. Select country and postal code.
4. Select town (if multiple are found).
5. Select a fuel type and search area (postal code only, 5 km or 10 km from the selected town).

You can add multiple entries (for example, different postal codes and/or fuel types).

## Entities

Each config entry creates:

- Station price sensors (one entity per station returned by carbu.com).
- One lowest-price summary sensor for that entry.
- One prediction sensor for supported fuels in Belgium.

## Development

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
uv python install 3.14
uv sync
uv run ruff check custom_components tests
uv run pytest
```

Runtime dependencies are declared in `project.dependencies`, development tooling lives in
`dependency-groups.dev`, and the resolved environment is locked in `uv.lock`.

## License

MIT
