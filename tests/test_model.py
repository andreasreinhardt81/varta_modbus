"""Tests for VARTA battery register model power-limit normalization."""

from types import SimpleNamespace

import pytest

from custom_components.varta_modbus.vendor.varta_modbus.model import (
    Battery,
    VartaState,
    validate_maximum_charging_power,
    validate_maximum_discharging_power,
)


@pytest.mark.parametrize(
    ("requested", "expected"),
    [
        (0, 0),
        (1, 0),
        (50, 0),
        (99, 0),
        (100, 0),
        (101, 500),
        (250, 500),
        (498, 500),
        (499, 500),
        (500, 500),
        (501, 501),
        (1000, 1000),
        (4000, 4000),
    ],
)
def test_normalize_maximum_charging_power(requested, expected):
    """Charge limits between 0 and 500 W are corrected at 100 W."""
    assert validate_maximum_charging_power(requested) == expected


@pytest.mark.parametrize(
    ("requested", "expected"),
    [
        (0, 0),
        (-1, 0),
        (-50, 0),
        (-99, 0),
        (-100, 0),
        (-101, -500),
        (-250, -500),
        (-498, -500),
        (-499, -500),
        (-500, -500),
        (-501, -501),
        (-1000, -1000),
        (-4000, -4000),
    ],
)
def test_normalize_maximum_discharging_power(requested, expected):
    """Discharge limits between -500 and 0 W are corrected at -100 W."""
    assert validate_maximum_discharging_power(requested) == expected


@pytest.mark.parametrize(
    ("validator", "requested", "expected"),
    [
        (validate_maximum_charging_power, 100.9, 0),
        (validate_maximum_charging_power, 101.9, 500),
        (validate_maximum_discharging_power, -100.9, 0),
        (validate_maximum_discharging_power, -101.9, -500),
    ],
)
def test_power_limit_casts_to_integer(validator, requested, expected):
    """Validators convert numeric inputs to integers before correction."""
    assert validator(requested) == expected


@pytest.mark.parametrize(
    ("validator", "requested"),
    [
        (validate_maximum_charging_power, "500"),
        (validate_maximum_discharging_power, "-500"),
    ],
)
def test_power_limit_accepts_integer_strings(validator, requested):
    """Integer-like strings are converted to integers."""
    assert validator(requested) == int(requested)


@pytest.mark.parametrize(
    ("validator", "requested"),
    [
        (validate_maximum_charging_power, "not-a-number"),
        (validate_maximum_discharging_power, "not-a-number"),
    ],
)
def test_power_limit_rejects_non_numeric_input(validator, requested):
    """Non-numeric values still fail conversion to integer."""
    with pytest.raises(ValueError):
        validator(requested)


def test_power_registers_exist():
    """The two writable power limit registers remain defined on Battery."""
    assert hasattr(Battery, "maximum_charging_power")
    assert hasattr(Battery, "maximum_discharging_power")


def test_varta_state_values():
    """The battery state register enumeration remains stable."""
    assert VartaState.BUSY == 0
    assert VartaState.RUN == 1
    assert VartaState.CHARGE == 2
    assert VartaState.DISCHARGE == 3
    assert VartaState.STANDBY == 4
    assert VartaState.ERROR == 5
    assert VartaState.SERVICE == 6
    assert VartaState.ISLANDING == 7


@pytest.mark.parametrize(
    ("active_power", "expected_charging", "expected_discharging"),
    [
        (None, None, None),
        (0, 0, 0),
        (1500, 1500, 0),
        (-1200, 0, 1200),
    ],
)
def test_battery_derived_power_properties(
    active_power, expected_charging, expected_discharging
):
    """Cover both branches of the derived battery power properties."""
    battery = SimpleNamespace(active_power=active_power)
    charging = Battery.charging_power.fget(battery)
    discharging = Battery.discharging_power.fget(battery)

    assert charging == expected_charging
    assert discharging == expected_discharging
