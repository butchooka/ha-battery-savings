# Battery Savings for Home Assistant

**English** · [Deutsch](README.de.md)

A home battery loses energy with every charge, and stored solar power could have been fed into the grid instead. So what does the battery really bring? Battery Savings calculates this from the meters you already have, hour by hour, and also for the past.

![Ready-made view: savings, energy per month, self-sufficiency, and payback](docs/images/dashboard.en.png)

## Features

- **What the battery really brings:** charged, discharged, loss, efficiency, and savings. In total, today, and for this and last month or year.
- **Reaches back** to the first common hour of your meters. If a meter is new, a power sensor can provide the time before it.
- **Any meter works:** totals, daily meters, power in W, or one power which changes its sign.
- **AC-coupled, DC-coupled, and hybrid devices,** also several batteries at the same time.
- **Solar or grid:** the grid meters tell for every hour whether the battery was charged from surplus or from the grid.
- **Prices from the energy dashboard,** including earlier prices from the recorded costs. Or your own price list with dates.
- **Payback** for the whole installation, the solar panels, and the battery: purchases, sales, subsidies, repairs, and a seasonal forecast of the date.
- **With and without battery:** self-sufficiency, self-consumption, and savings.
- **Statistics for the energy dashboard.** They can replace the meters of your battery there, and you can undo it.
- **A ready-made view** with native cards, added to a dashboard of your choice.
- **What if:** an action calculates the last year with another capacity or other prices.
- **Messages in Repairs** if the values are not plausible, the efficiency drops, or the battery costs more than it saves.
- Set up completely in the user interface, with an example calculation. English and German.

![Setup, example calculation, and a booking](docs/images/setup.en.png)

## Requirements

- Home Assistant 2026.12 or newer
- Sensors for charging and discharging with long-term statistics, as energy or as power
- Recommended: solar, grid import, and grid export in the energy dashboard, with prices

<!-- ha-marketplace:exclude-start -->
## Installation

[![Open your Home Assistant instance and open a repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=butchooka&repository=ha-battery-savings&category=integration)

1. Select the button above. Or open **Marketplace** > **Add from link** and enter `https://github.com/butchooka/ha-battery-savings`.
2. Select **Install**.

**Manual installation:** copy the folder `custom_components/battery_savings` into the folder `custom_components` of your configuration, and restart Home Assistant.
<!-- ha-marketplace:exclude-end -->

## Configuration

[![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=battery_savings)

Go to **Settings** > **Devices & services** > **Add integration**, and select **Battery Savings**. The setup shows an example calculation before it creates anything. If the values look wrong, select **Change the details**.

### Choose the right meters

Many batteries report two different values:

| Measuring point | Contains |
| --- | --- |
| **Connection:** the plug, or AC input and AC output | All losses, also those of the inverter and the device itself |
| **Battery:** into and out of the cells | Only the losses of the cells |

**The connection is what counts for the savings.** Values of the battery also work, but the result is then too good. If the same device also measures at the connection, the setup suggests these values. For a battery which is already set up, there is a message in **Settings** > **System** > **Repairs**.

### Battery

| Option | Meaning |
| --- | --- |
| Connection of the battery | AC-coupled, DC-coupled between the panels and the inverter, or a hybrid device |
| Measurement | Separate for charging and discharging, or one power with a sign |
| Charging, discharging | Energy or power, the unit does not matter |
| Earlier meter | Optional, fills the time before the first hour of the meter above |
| Measuring point | See above, only for AC-coupled batteries |
| Efficiency of the inverter | Only for DC-coupled and hybrid devices, 96 % by default |
| Solar meter is behind the battery | Only for DC-coupled and hybrid devices, so nothing is counted twice |
| Usable capacity | Optional, for full cycles and the state of charge |
| State of charge | Optional. What is still stored then does not count as a loss |

More batteries, and all bookings, are added on the page of the integration.

### Bookings

Every payment is one booking: purchase, sale, subsidy, maintenance, repair, or disposal. A replacement is the sale of the old part and the purchase of the new one. The savings so far are kept. With the size in kWp or kWh, the forecast knows about an extension. Money that was saved before the first data can be booked as well.

### Options

Select the gear icon of the entry:

- **Meters, prices, and sensors:** other sources, an own price list, and which sensors exist
- **Add a view to a dashboard:** appends the view shown above. Existing views are not changed.
- **Replace the meters in the energy dashboard:** see below

### Entity IDs

They follow a fixed pattern in every language. For a battery called *Garage* and an installation called *House*:

| Example | Value |
| --- | --- |
| `sensor.garage_savings_total` | Money saved since the first data |
| `sensor.garage_savings_month_to_date` | This month until now |
| `sensor.garage_loss_last_month` | Loss of last month in kWh |
| `sensor.garage_efficiency_total` | Efficiency, with a table of all months as attribute |
| `sensor.house_self_sufficiency_year_to_date` | Self-sufficiency of this year |
| `sensor.house_self_sufficiency_without_year_to_date` | The same without the battery |
| `sensor.house_battery_payback` | Expected date of the payback |

### How the savings are calculated

For every hour:

`to the house × price + to the grid × compensation − from solar × compensation − from the grid × price`

An example without charging from the grid: 45 kWh were charged and 30 kWh discharged into the house, with 0.30 and 0.08 per kWh. The loss is 15 kWh, the efficiency 67 %, and the savings are 30 × 0.30 − 45 × 0.08 = 5.40.

**Solar or grid:** if the panels delivered at least as much in an hour as was charged, it counts as solar surplus. Import in the same hour is then caused by a cloud or a kettle, not by the battery. In all other hours, the grid meters show how much was charged from the grid.

Storing solar power saves money as long as the efficiency is higher than compensation ÷ price. That value is available as a sensor.

### Energy dashboard

- The solar production always stays the original meter. The energy from the battery is already part of it, so do not add both.
- The integration writes its own statistics, for example `battery_savings:garage_charged`. Your original statistics are never changed.
- With **Replace the meters in the energy dashboard**, the battery shows the values at the connection there, also for the past. The previous meters are remembered, and the same menu puts them back. This also happens if you remove the battery or the integration.
- The battery total in the energy dashboard is discharging minus charging. It is always negative, because that is the loss. It does not mean negative savings.

### What if

The action `battery_savings.simulate` returns the savings of the last year with other values:

```yaml
action: battery_savings.simulate
data:
  config_entry_id: 01KEXAMPLE0000000000000000
  capacity: 10
  buy_price: 0.35
response_variable: result
```

Other prices are exact. For another capacity, the difference between two ideal batteries is added to the measured result, so it is an estimate. With `sale_value`, the response also contains what would be left after selling the battery today.

### Payback forecast

The forecast uses the savings of the last twelve months, month by month. So a battery that was installed in spring does not look too good. Months before the battery existed are estimated from the solar production of that month. If that is not possible, there is no date, and the attribute `reason` tells you why.

## Known limitations

- The calculation assumes that stored solar surplus would have been fed into the grid and paid for.
- The calculation uses hourly values, shorter changes are not visible. If you charge the battery from the grid on purpose while there is a lot of sun, it therefore counts as solar surplus.
- Without meters for solar, grid import, and grid export, the calculation assumes charging from surplus and discharging into the house. There are no values for the whole installation then.
- For DC-coupled and hybrid devices, the efficiency of the inverter is a fixed number.
- The current hour is not included. Corrected statistics show up after the next night, or when you reload the entry.
- A view cannot be added to dashboards from YAML files or to generated dashboards.

## License

[MIT](LICENSE)
