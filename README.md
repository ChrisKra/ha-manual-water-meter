# <img src="https://raw.githubusercontent.com/ChrisKra/ha-manual-water-meter/main/brand/icon.png" alt="" width="56" align="absmiddle"> Manual Water Meter

[![Validate](https://github.com/ChrisKra/ha-manual-water-meter/actions/workflows/validate.yml/badge.svg)](https://github.com/ChrisKra/ha-manual-water-meter/actions/workflows/validate.yml)

A Home Assistant integration for water meters you read by hand. Every now and then you type in the number on the meter, and the integration spreads the water used since the last reading evenly over every hour in between. It writes the result to Home Assistant's long-term statistics, so the Energy dashboard shows your water use per day and per hour.

<p>
  <img src="https://raw.githubusercontent.com/ChrisKra/ha-manual-water-meter/main/images/dashboard-light.png" alt="Manual Water Meter – light theme" width="49%">
  <img src="https://raw.githubusercontent.com/ChrisKra/ha-manual-water-meter/main/images/dashboard-dark.png" alt="Manual Water Meter – dark theme" width="49%">
</p>

- **Quick entry**: type the reading into a number box on any dashboard; it counts as taken now
- **Past readings**: add one with a date picker, or paste a whole list from a notebook or spreadsheet
- **Even spread**: usage between two readings is split over every hour in between, partial hours included
- **Energy dashboard**: shows up as a water source, with backfilled daily and hourly history
- **Costs**: price per m³ plus a monthly fee, applied to past readings too, with price changes from a given date
- **Safe**: a reading lower than an earlier one is rejected, and the last reading can be removed again
- Several meters, setup in the UI, English and German, no YAML required
- Brings its own icon (shown from Home Assistant 2026.3 on)

## Installation

### HACS (recommended)

[![Open your Home Assistant instance and open this repository in HACS.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=ChrisKra&repository=ha-manual-water-meter&category=integration)

Or add it by hand:

1. Open **HACS** → menu (⋮) → **Custom repositories**
2. Add `https://github.com/ChrisKra/ha-manual-water-meter` with type **Integration**
3. Download **Manual Water Meter** and restart Home Assistant

### Manual

1. Download the latest release
2. Copy `custom_components/manual_water_meter` to `config/custom_components/`
3. Restart Home Assistant

## Setup

[![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=manual_water_meter)

Go to **Settings** → **Devices & services** → **Add integration** → **Manual Water Meter**. Give the meter a name and, if you like, the current reading. It is saved as the first reading.

<p>
  <img src="https://raw.githubusercontent.com/ChrisKra/ha-manual-water-meter/main/images/setup-search.png" alt="Searching for the integration" width="49%">
  <img src="https://raw.githubusercontent.com/ChrisKra/ha-manual-water-meter/main/images/setup-form.png" alt="Setup dialog" width="49%">
</p>

To see your water use in the Energy dashboard, open the Energy settings (**Settings** → **Dashboards** → **Energy**), switch to the **Water** tab, click **Add water source** and pick your meter.

<img src="https://raw.githubusercontent.com/ChrisKra/ha-manual-water-meter/main/images/energy-water-source.png" alt="The meter set up as water source" width="60%">

## Usage

### Enter a reading now

Type the number from the meter into the **Enter reading** box and press Enter. If the number is lower than an earlier reading, nothing is saved and you see why:

<img src="https://raw.githubusercontent.com/ChrisKra/ha-manual-water-meter/main/images/error-lower-reading.png" alt="Error for a reading that is lower than the previous one" width="60%">

### The Configure menu

Everything else lives behind the meter's **Configure** button (the gear icon in **Settings** → **Devices & services** → **Manual Water Meter**):

<img src="https://raw.githubusercontent.com/ChrisKra/ha-manual-water-meter/main/images/configure-menu.png" alt="Configure menu" width="60%">

- **Add a reading**: a reading with a date and time picker, for example one you wrote down this morning. The field starts at the last reading, so you usually only change the last digits.
- **Import several readings**: paste one reading per line. Dates as `2026-11-30 08:00` or `30.11.2026 08:00`; separate with a semicolon, a tab or a space; decimal commas work. Lines can be in any order. If one line is wrong, nothing is imported and the line is shown.
- **Remove the last reading**: undo a typo.
- **Price and costs**: see [Costs](#costs).

<p>
  <img src="https://raw.githubusercontent.com/ChrisKra/ha-manual-water-meter/main/images/configure-add-reading.png" alt="Add a reading" width="49%">
  <img src="https://raw.githubusercontent.com/ChrisKra/ha-manual-water-meter/main/images/configure-import.png" alt="Import several readings" width="49%">
</p>

### Enter a reading from a script or automation

Use the `manual_water_meter.add_reading` action (**Settings** → **Tools** → **Actions**, a script or an automation):

```yaml
action: manual_water_meter.add_reading
data:
  config_entry_id: 01J...            # pick the meter in UI mode
  reading: 1201.61
  timestamp: "2026-12-10 20:00:00"   # optional, local time; leave out for now
```

You can enter readings in any order; each one is placed between the readings before and after it. A reading with the same timestamp as an existing one replaces it.

### Fix a typo

**Configure** → **Remove the last reading**, or the `manual_water_meter.remove_last_reading` action, deletes the most recent reading and rebuilds the meter's statistics.

### Dashboard card

The cards in the screenshots above are built-in cards; the chart uses the meter's statistic (see the `statistic_id` attribute of **Last reading**):

```yaml
type: statistics-graph
title: Daily water use
entities:
  - entity: manual_water_meter:water_meter_a1b2c3
    name: Water meter
stat_types: [change]
chart_type: bar
period: day
days_to_show: 30
```

## Costs

Under **Configure** → **Price and costs**, enter the price per m³ and, if your utility charges one, a fixed monthly fee. In Germany, use the price including the wastewater charge (Abwasser) if it is billed per m³ of fresh water.

<img src="https://raw.githubusercontent.com/ChrisKra/ha-manual-water-meter/main/images/configure-price.png" alt="Price and costs" width="60%">

- **No date**: the price applies to all readings, including the ones you entered before you set a price.
- **With a "Valid from" date**: the price applies from that day on; older readings keep the price they had. Use this when your utility changes its prices.
- **Both fields empty**: cost tracking is switched off and the cost history is removed.

The costs are written to a second statistic, **&lt;meter&gt; cost**, spread over the hours exactly like the usage. The monthly fee is spread evenly over the hours of each month. To show costs in the Energy dashboard, open your water source in the Energy settings, set **Cost tracking** to **Use an entity tracking the total costs** and pick **&lt;meter&gt; cost**. (Home Assistant's own "current price" and "static price" options only work for normal sensors, which is why they are greyed out.)

<p>
  <img src="https://raw.githubusercontent.com/ChrisKra/ha-manual-water-meter/main/images/energy-cost-source.png" alt="Picking the cost statistic" width="49%">
  <img src="https://raw.githubusercontent.com/ChrisKra/ha-manual-water-meter/main/images/energy-costs.png" alt="Energy dashboard with costs" width="49%">
</p>

Meters set up before costs were added keep working unchanged; nothing is calculated until you set a price.

## How the usage is spread

| Situation | What gets written |
| --- | --- |
| Between two readings | The difference is spread evenly over time: each full hour gets the same share, and the hours containing the readings get a share for the minutes they cover |
| After the latest reading | Nothing, until the next reading arrives; then the gap is filled in |
| Reading inserted in the past | The hours between its neighbours are recalculated |
| Last reading removed | The meter's statistics are cleared and rebuilt from the remaining readings |

Example: 100.000 m³ on Monday 00:00 and 104.800 m³ on Wednesday 00:00 is 4.8 m³ over 48 hours, so each hour gets 0.1 m³ and each day 2.4 m³.

<p>
  <img src="https://raw.githubusercontent.com/ChrisKra/ha-manual-water-meter/main/images/energy-month.png" alt="Energy dashboard, month view" width="49%">
  <img src="https://raw.githubusercontent.com/ChrisKra/ha-manual-water-meter/main/images/energy-day.png" alt="Energy dashboard, day view" width="49%">
</p>

The history is stored as an external statistic (`manual_water_meter:<name>_<id>`, and `…_cost` for costs), because Home Assistant does not let an integration rewrite the recorded history of an ordinary sensor. That statistic is what you pick in the Energy dashboard.

## Entities

<img src="https://raw.githubusercontent.com/ChrisKra/ha-manual-water-meter/main/images/device.png" alt="Device page" width="60%">

| Entity | Description |
| --- | --- |
| `number.<meter>_enter_reading` | Input for a new reading (m³); shows the latest reading |
| `sensor.<meter>_last_reading` | Latest reading (m³). Attributes: `statistic_id`, `reading_count` |
| `sensor.<meter>_last_reading_time` | When the latest reading was taken |
| `sensor.<meter>_average_daily_usage` | Liters per day between the last two readings |

## Actions

| Action | Field | Required | Description |
| --- | --- | --- | --- |
| `manual_water_meter.add_reading` | `config_entry_id` | yes | The meter |
| | `reading` | yes | Value on the meter in m³ |
| | `timestamp` | no | When it was read, local time. Default: now |
| `manual_water_meter.remove_last_reading` | `config_entry_id` | yes | The meter |

To find a meter's `config_entry_id`, pick the meter in the action's UI mode and switch to YAML mode, or enter `{{ config_entry_id('number.<meter>_enter_reading') }}` under **Settings** → **Tools** → **Template**.

<img src="https://raw.githubusercontent.com/ChrisKra/ha-manual-water-meter/main/images/action-add-reading.png" alt="Add reading action in the developer tools" width="60%">

## Removing a meter

Deleting the integration entry deletes its stored readings. The statistics stay so your history remains in the Energy dashboard; remove them under **Settings** → **Tools** → **Statistics** if you don't want them.

## Development

```bash
uv venv -p 3.13 && uv pip install -r requirements_test.txt
.venv/bin/pytest
```

## License

MIT
