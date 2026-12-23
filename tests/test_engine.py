"""Test the hourly calculation against results worked out by hand."""

from datetime import datetime

import pytest

from custom_components.battery_savings.const import Period, Topology
from custom_components.battery_savings.engine import (
    BatteryMeters,
    BatterySpec,
    Calculation,
    Figures,
    SiteMeters,
)
from custom_components.battery_savings.hourly import Column, Ledger
from custom_components.battery_savings.periods import Span, span_of

from .builders import Profile, column, daily, local

START = local(2026, 6, 1)
END = local(2026, 7, 2)
JUNE = Span(START.timestamp(), local(2026, 7, 1).timestamp())
BUY, SELL = 0.30, 0.08


def meters(
    charge: Profile, discharge: Profile, start: datetime = START, **others: Profile
) -> BatteryMeters:
    """Return the meters of a battery."""
    return BatteryMeters(
        charge=column(start, END, charge),
        discharge=column(start, END, discharge),
        **{name: column(start, END, profile) for name, profile in others.items()},
    )


def site(solar: Profile, bought: Profile, sold: Profile) -> SiteMeters:
    """Return the meters of the installation."""
    return SiteMeters(
        column(START, END, solar), column(START, END, bought), column(START, END, sold)
    )


def calculate(
    batteries: dict[str, tuple[BatterySpec, BatteryMeters]],
    installation: SiteMeters | None = None,
    end: datetime = END,
) -> Calculation:
    """Return the finished calculation with constant prices."""
    calculation = Calculation(batteries, installation or SiteMeters())
    count = round((end.timestamp() - calculation.ledger.first) / 3600)
    calculation.extend(end.timestamp(), [BUY] * count, [SELL] * count)
    return calculation


def test_one_month_by_hand() -> None:
    """Test an AC battery: 30 days with 1.5 kWh in and 1.0 kWh out."""
    spec = BatterySpec("a")
    battery = meters(daily(h12=1.0, h13=0.5), daily(h20=0.6, h21=0.4))
    result = calculate({"a": (spec, battery)}).battery("a", JUNE)
    assert result.charged == pytest.approx(45)
    assert result.discharged == pytest.approx(30)
    assert result.loss == pytest.approx(15)
    assert result.efficiency == pytest.approx(66.6667)
    # Bought 30 kWh less, but 45 kWh were not fed in.
    assert result.savings == pytest.approx(30 * 0.30 - 45 * 0.08)
    assert result.complete


def test_no_value_before_the_first_data() -> None:
    """Test a month before the battery existed, and one in which it was installed."""
    battery = meters(1.0, 0.5, start=local(2026, 6, 10))
    calculation = calculate({"a": (BatterySpec("a"), battery)})
    may = span_of(Period.LAST_MONTH, local(2026, 6, 15))
    assert calculation.battery("a", may) == Figures()
    june = calculation.battery("a", JUNE)
    assert june.charged == 21 * 24
    assert june.since == local(2026, 6, 10).timestamp()
    assert not june.complete
    assert calculation.battery("a", span_of(Period.TOTAL, END)).complete


def test_common_start() -> None:
    """Test that charging counts only since discharging is known as well."""
    battery = BatteryMeters(
        charge=column(START, END, 1.0),
        discharge=column(local(2026, 6, 21), END, 0.8),
    )
    result = calculate({"a": (BatterySpec("a"), battery)}).battery("a", JUNE)
    assert result.charged == pytest.approx(240)
    assert result.discharged == pytest.approx(192)
    assert result.efficiency == pytest.approx(80)


def test_stored_energy_is_no_loss() -> None:
    """Test a battery which is full at the end of the period."""
    spec = BatterySpec("a", capacity=2.0)
    battery = meters(
        lambda t: 0.125 if t.day <= 1 else 0.0,
        0.0,
        soc=lambda t: min(100, 50 + (t.day - 1) * 24 + t.hour) if t.day < 3 else 100,
    )
    result = calculate({"a": (spec, battery)}).battery("a", JUNE)
    # From 50 to 100 percent of 2 kWh
    assert result.stored == pytest.approx(1.0)
    assert result.loss == pytest.approx(3 - 1)
    assert result.efficiency == pytest.approx(100 / 3)


def test_gap_in_the_state_of_charge() -> None:
    """Test that missing hours do not lose the change of the stored energy."""
    spec = BatterySpec("a", capacity=1.0)
    battery = meters(
        1.0, 0.5, soc=lambda t: None if t.day == 5 else 20 if t.day < 5 else 80
    )
    result = calculate({"a": (spec, battery)}).battery("a", JUNE)
    assert result.stored == pytest.approx(0.6)


def test_charging_from_the_grid() -> None:
    """Test the price of energy which was bought at night to fill the battery."""
    battery = meters(daily(h2=1.0, h12=1.0), daily(h20=1.5))
    installation = site(
        solar=daily(h12=1.6),
        # The house needs 0.1 kWh at night, 0.2 at noon, and 2.0 in the evening.
        bought=daily(h2=1.1, h20=0.5),
        sold=daily(h12=0.4),
    )
    calculation = calculate({"a": (BatterySpec("a"), battery)}, installation)
    result = calculation.battery("a", JUNE)
    assert result.from_grid == pytest.approx(30)
    assert result.to_grid == pytest.approx(0)
    assert result.savings == pytest.approx(
        45 * 0.30 - 30 * 0.30 - 30 * 0.08,
    )


def test_import_in_a_sunny_hour() -> None:
    """Test a kettle at noon: the battery was still charged with surplus."""
    battery = meters(daily(h12=0.3), daily(h20=0.2))
    installation = site(daily(h12=0.6), daily(h12=0.2), daily(h12=0.1))
    calculation = calculate({"a": (BatterySpec("a"), battery)}, installation)
    result = calculation.battery("a", JUNE)
    assert result.from_grid == 0
    assert result.savings == pytest.approx(30 * (0.2 * 0.30 - 0.3 * 0.08))
    # Without the battery, the 0.3 kWh would have been exported as well.
    house = calculation.site(JUNE)
    assert house.self_consumption_without == pytest.approx(0.2 / 0.6 * 100)


def test_more_charged_than_the_sun_delivers() -> None:
    """Test a battery which is charged on purpose while there is little sun."""
    battery = meters(daily(h12=1.0), daily(h20=0.8))
    # The house needs 0.5 kWh and takes the solar power first.
    installation = site(daily(h12=0.3), daily(h12=1.2), 0.0)
    result = calculate({"a": (BatterySpec("a"), battery)}, installation).battery(
        "a", JUNE
    )
    assert result.from_grid == pytest.approx(30)

    # At least the part which the panels cannot have delivered
    installation = site(daily(h12=0.3), daily(h12=0.9), daily(h12=0.3))
    result = calculate({"a": (BatterySpec("a"), battery)}, installation).battery(
        "a", JUNE
    )
    assert result.from_grid == pytest.approx(21)


def test_export_at_night_comes_from_the_battery() -> None:
    """Test a fixed power: too much in one half of the hour, too little in the other."""
    battery = meters(daily(h12=0.3), daily(h2=0.1))
    installation = site(daily(h12=0.6), daily(h2=0.16), daily(h2=0.03))
    result = calculate({"a": (BatterySpec("a"), battery)}, installation).battery(
        "a", JUNE
    )
    assert result.to_grid == pytest.approx(0.9)


def test_dc_battery_is_never_charged_from_the_grid() -> None:
    """Test import while a battery between the panels and the inverter is charged."""
    spec = BatterySpec("a", Topology.DC, inverter=0.95, solar_after=True)
    battery = meters(daily(h12=1.0), daily(h20=0.9))
    # The solar meter only sees what the battery leaves over.
    installation = site(daily(h12=0.1, h20=0.855), daily(h12=0.7), 0.0)
    result = calculate({"a": (spec, battery)}, installation).battery("a", JUNE)
    assert result.from_grid == 0
    assert result.savings == pytest.approx(30 * (0.855 * 0.30 - 0.95 * 0.08))


def test_hybrid_device_in_the_sun() -> None:
    """Test that its own surplus never counts as grid energy, only its AC input."""
    spec = BatterySpec("a", Topology.HYBRID, inverter=1.0)
    battery = BatteryMeters(
        charge=column(START, END, daily(h12=0.2)),
        solar_input=column(START, END, daily(h12=1.0)),
        discharge=column(START, END, daily(h20=0.9)),
    )
    installation = site(daily(h12=1.0), daily(h12=0.7), 0.0)
    result = calculate({"a": (spec, battery)}, installation).battery("a", JUNE)
    assert result.charged == pytest.approx(36)
    assert result.from_grid == pytest.approx(6)


def test_discharging_into_the_grid() -> None:
    """Test a battery which delivers more than the house needs."""
    battery = meters(daily(h12=1.0), daily(h20=0.8))
    installation = site(daily(h12=1.2), 0.0, daily(h12=0.1, h20=0.3))
    result = calculate({"a": (BatterySpec("a"), battery)}, installation).battery(
        "a", JUNE
    )
    assert result.to_grid == pytest.approx(9)
    assert result.savings == pytest.approx((0.5 * 0.30 + 0.3 * 0.08 - 1.0 * 0.08) * 30)


def test_both_directions_within_one_hour() -> None:
    """Test clouds: the battery charges and discharges, the grid is not involved."""
    battery = meters(daily(h12=0.3), daily(h12=0.2))
    installation = site(daily(h12=0.6), 0.0, 0.0)
    result = calculate({"a": (BatterySpec("a"), battery)}, installation).battery(
        "a", JUNE
    )
    assert result.from_grid == 0
    assert result.to_grid == 0
    assert result.savings == pytest.approx((0.2 * 0.30 - 0.3 * 0.08) * 30)


def test_idle_battery_saves_nothing() -> None:
    """Test import and export within the same hour without the battery."""
    installation = site(1.0, 0.2, 0.2)
    calculation = calculate({"a": (BatterySpec("a"), meters(0.0, 0.0))}, installation)
    assert calculation.battery("a", JUNE).savings == 0
    assert calculation.battery("a", JUNE).efficiency is None
    result = calculation.site(JUNE)
    assert result.battery_savings == 0
    # The house uses 1.0 and buys only 0.2.
    assert result.solar_savings == pytest.approx(720 * (0.8 * 0.30 + 0.2 * 0.08))


def test_installation() -> None:
    """Test self-consumption and self-sufficiency with and without the battery."""
    battery = meters(daily(h12=1.0), daily(h20=0.8))
    # Consumption: 0.5 at noon and 1.0 in the evening
    installation = site(daily(h12=2.0), daily(h20=0.2), daily(h12=0.5))
    calculation = calculate({"a": (BatterySpec("a"), battery)}, installation)
    result = calculation.site(JUNE)
    assert result.self_sufficiency == pytest.approx(1.3 / 1.5 * 100)
    assert result.self_sufficiency_without == pytest.approx(0.5 / 1.5 * 100)
    assert result.self_consumption == pytest.approx(75)
    assert result.self_consumption_without == pytest.approx(25)
    assert result.solar_savings == pytest.approx(30 * (0.5 * 0.30 + 1.5 * 0.08))
    assert result.battery_savings == pytest.approx(30 * (0.8 * 0.30 - 1.0 * 0.08))
    # Together: what the same consumption would have cost without solar power
    assert result.total_savings == pytest.approx(
        30 * (1.5 * 0.30 - 0.2 * 0.30 + 0.5 * 0.08)
    )


def test_dc_battery_in_front_of_the_inverter() -> None:
    """Test that the inverter is no loss of the battery, and nothing counts twice."""
    spec = BatterySpec("a", Topology.DC, inverter=0.95, solar_after=True)
    # 3 kWh from the panels: 1 into the battery, 2 through the inverter
    battery = meters(daily(h12=1.0), daily(h20=0.9))
    installation = site(
        solar=daily(h12=1.9, h20=0.855), bought=0.0, sold=daily(h12=1.4)
    )
    calculation = calculate({"a": (spec, battery)}, installation)
    result = calculation.battery("a", JUNE)
    assert result.charged == pytest.approx(30)
    assert result.discharged == pytest.approx(27)
    assert result.loss == pytest.approx(3)
    assert result.efficiency == pytest.approx(90)
    assert result.savings == pytest.approx(30 * (0.855 * 0.30 - 0.95 * 0.08))
    house = calculation.site(JUNE)
    # Consumption is 0.5 at noon and 0.855 in the evening, all of it from the sun.
    assert house.self_sufficiency == pytest.approx(100)
    assert house.total_savings == pytest.approx(30 * (1.355 * 0.30 + 1.4 * 0.08))
    # Without the battery, the panels would have delivered 2.85 kWh.
    assert house.self_consumption_without == pytest.approx(0.5 / 2.85 * 100)


def test_hybrid_device() -> None:
    """Test a device with solar input, where some power passes straight through."""
    spec = BatterySpec("a", Topology.HYBRID, inverter=0.9)
    battery = BatteryMeters(
        # Charged with 0.3 kWh from the grid at night
        charge=column(START, END, daily(h2=0.3)),
        solar_input=column(START, END, daily(h12=1.0)),
        # 0.4 kWh at noon come directly from the sun.
        discharge=column(START, END, daily(h12=0.4, h20=0.6)),
    )
    installation = site(daily(h12=1.0), daily(h2=0.3), 0.0)
    result = calculate({"a": (spec, battery)}, installation).battery("a", JUNE)
    assert result.charged == pytest.approx(30 * (0.3 + 0.9 - 0.4))
    assert result.discharged == pytest.approx(30 * 0.6)
    assert result.from_grid == pytest.approx(9)


def test_two_batteries_share_the_grid_energy() -> None:
    """Test that both batteries together get the same result as one big one."""
    installation = site(daily(h12=1.5), daily(h2=1.0), 0.0)
    small = meters(daily(h2=0.25, h12=0.5), daily(h20=0.6))
    big = meters(daily(h2=0.75, h12=0.5), daily(h20=0.9))
    both = meters(daily(h2=1.0, h12=1.0), daily(h20=1.5))
    calculation = calculate(
        {"s": (BatterySpec("s"), small), "b": (BatterySpec("b"), big)}, installation
    )
    single = calculate({"a": (BatterySpec("a"), both)}, installation)
    first = calculation.battery("s", JUNE)
    second = calculation.battery("b", JUNE)
    assert first.from_grid == pytest.approx(7.5)
    assert second.from_grid == pytest.approx(22.5)
    assert first.savings + second.savings == pytest.approx(
        single.battery("a", JUNE).savings
    )
    assert calculation.site(JUNE).battery_savings == pytest.approx(
        single.site(JUNE).battery_savings
    )


def test_grid_meter_which_is_newer_than_the_battery() -> None:
    """Test the assumption for the time before: only solar surplus was stored."""
    battery = meters(daily(h2=1.0), daily(h20=0.8))
    installation = SiteMeters(
        grid_import=column(local(2026, 6, 16), END, daily(h2=1.0))
    )
    result = calculate({"a": (BatterySpec("a"), battery)}, installation).battery(
        "a", JUNE
    )
    assert result.from_grid == pytest.approx(15)
    assert result.savings == pytest.approx(24 * 0.30 - 15 * 0.08 - 15 * 0.30)


def test_hours_can_be_added_later() -> None:
    """Test that an update brings the same result as a new calculation."""
    battery = meters(daily(h12=1.0), daily(h20=0.8), soc=lambda t: 10 + 3 * t.hour)
    spec = BatterySpec("a", capacity=1.6)
    installation = site(daily(h12=2.0), daily(h20=0.2), daily(h12=0.5))
    count = 31 * 24
    complete = calculate({"a": (spec, battery)}, installation)
    stepwise = Calculation({"a": (spec, battery)}, installation)
    for end in (local(2026, 6, 10, 13), local(2026, 6, 10, 14), END, END):
        stepwise.extend(end.timestamp(), [BUY] * count, [SELL] * count)
    assert stepwise.ledger.count == complete.ledger.count
    assert stepwise.battery("a", JUNE) == complete.battery("a", JUNE)
    assert stepwise.site(JUNE) == complete.site(JUNE)


def test_nothing_configured() -> None:
    """Test an installation without any data."""
    calculation = Calculation({"a": (BatterySpec("a"), BatteryMeters())}, SiteMeters())
    calculation.extend(END.timestamp(), [], [])
    assert calculation.empty
    assert calculation.battery("a", JUNE) == Figures()
    assert calculation.site(JUNE).battery_savings is None


def test_power_and_energy_give_the_same_result() -> None:
    """Test a meter whose first days come from a power sensor."""
    energy = column(local(2026, 6, 11), END, daily(h12=1.0))
    power = column(START, END, daily(h12=1.0))
    combined = energy.preceded_by(power)
    assert list(combined.rows()) == list(power.rows())
    assert combined.first == START.timestamp()
    assert energy.preceded_by(None) is energy
    assert Column().preceded_by(power) is power


def test_ledger_positions() -> None:
    """Test limits which are not on a full hour, and outside of the data."""
    ledger = Ledger(3600, ["x", "y"])
    for value in (1, 2, 3):
        ledger.add({"x": value})
    assert ledger.total("x", Span(0, 1e9)) == 6
    assert ledger.total("x", Span(7200, 10800)) == 2
    assert ledger.total("x", Span(7201, 10801)) == 3
    assert ledger.total("x", Span(0, 3600)) is None
    assert ledger.total("y", Span(0, 1e9)) is None
    assert list(ledger.cumulative("x")) == [(3600, 1), (7200, 3), (10800, 6)]
    assert list(ledger.cumulative("y")) == []
