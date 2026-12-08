"""Tests for VARTA external power control and input normalization."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from custom_components.varta_modbus.vendor.varta_modbus.external_control import (
    ExternalControl,
)

MODULE = "custom_components.varta_modbus.vendor.varta_modbus.external_control"


@pytest.mark.parametrize(
    ("method_name", "register", "value"),
    [
        ("async_set_discharging_power", "maximum_discharging_power", -4000),
        ("async_set_discharging_power", "maximum_discharging_power", -501),
        ("async_set_discharging_power", "maximum_discharging_power", -500),
        ("async_set_discharging_power", "maximum_discharging_power", 0),
        ("async_set_charging_power", "maximum_charging_power", 0),
        ("async_set_charging_power", "maximum_charging_power", 500),
        ("async_set_charging_power", "maximum_charging_power", 501),
        ("async_set_charging_power", "maximum_charging_power", 4000),
    ],
)
async def test_accept_valid_power_limits(method_name, register, value):
    """Valid limits reach the battery without being changed."""
    battery = SimpleNamespace(write=AsyncMock())
    control = ExternalControl(battery)
    try:
        await getattr(control, method_name)(value)
        battery.write.assert_awaited_once_with(register, value)
        assert control.active
    finally:
        await control.async_stop()


@pytest.mark.parametrize(
    ("method_name", "register", "requested", "expected"),
    [
        ("async_set_charging_power", "maximum_charging_power", 1, 0),
        ("async_set_charging_power", "maximum_charging_power", 99, 0),
        ("async_set_charging_power", "maximum_charging_power", 100, 0),
        ("async_set_charging_power", "maximum_charging_power", 101, 500),
        ("async_set_charging_power", "maximum_charging_power", 250, 500),
        ("async_set_charging_power", "maximum_charging_power", 499, 500),
        ("async_set_discharging_power", "maximum_discharging_power", -1, 0),
        ("async_set_discharging_power", "maximum_discharging_power", -99, 0),
        ("async_set_discharging_power", "maximum_discharging_power", -100, 0),
        ("async_set_discharging_power", "maximum_discharging_power", -101, -500),
        ("async_set_discharging_power", "maximum_discharging_power", -250, -500),
        ("async_set_discharging_power", "maximum_discharging_power", -499, -500),
    ],
)
async def test_normalize_invalid_power_limits(
    method_name, register, requested, expected
):
    """Unsupported limits are corrected before the Modbus write."""
    battery = SimpleNamespace(write=AsyncMock())
    control = ExternalControl(battery)
    try:
        await getattr(control, method_name)(requested)
        battery.write.assert_awaited_once_with(register, expected)
        assert control.active
        if "charging" in method_name and "discharging" not in method_name:
            assert control._maximum_charging_power == expected
        else:
            assert control._maximum_discharging_power == expected
    finally:
        await control.async_stop()


async def test_failed_write_does_not_activate_external_control():
    """Failed Modbus writes must not activate the watchdog."""
    battery = SimpleNamespace(write=AsyncMock(side_effect=OSError("write failed")))
    control = ExternalControl(battery)
    with pytest.raises(OSError, match="write failed"):
        await control.async_set_charging_power(250)
    battery.write.assert_awaited_once_with("maximum_charging_power", 500)
    assert not control.active
    assert control._task is None


async def test_watchdog_refreshes_normalized_limits():
    """Watchdog periodically rewrites corrected charge and discharge limits."""
    battery = SimpleNamespace(write=AsyncMock())
    control = ExternalControl(battery)
    sleep_calls = 0

    async def fake_sleep(_interval: float) -> None:
        nonlocal sleep_calls
        sleep_calls += 1
        if sleep_calls > 1:
            raise asyncio.CancelledError

    with patch(f"{MODULE}.asyncio.sleep", side_effect=fake_sleep):
        await control.async_set_discharging_power(-250)
        await control.async_set_charging_power(250)
        battery.write.reset_mock()
        assert control._task is not None
        with pytest.raises(asyncio.CancelledError):
            await control._task

    assert battery.write.await_count == 2
    battery.write.assert_any_await("maximum_discharging_power", -500)
    battery.write.assert_any_await("maximum_charging_power", 500)
    await control.async_stop()


async def test_watchdog_continues_after_write_error():
    """A refresh error is logged but does not stop watchdog processing."""
    battery = SimpleNamespace(write=AsyncMock())
    control = ExternalControl(battery)
    sleep_calls = 0

    async def fake_sleep(_interval: float) -> None:
        nonlocal sleep_calls
        sleep_calls += 1
        if sleep_calls == 1:
            battery.write.side_effect = OSError("temporary failure")
            return
        raise asyncio.CancelledError

    with (
        patch(f"{MODULE}.asyncio.sleep", side_effect=fake_sleep),
        patch(f"{MODULE}._LOGGER.exception") as log_exception,
    ):
        await control.async_set_charging_power(250)
        assert control._task is not None
        with pytest.raises(asyncio.CancelledError):
            await control._task

    assert battery.write.await_count == 2
    battery.write.assert_any_await("maximum_charging_power", 500)
    log_exception.assert_called_once()
    await control.async_stop()


async def test_stop_when_not_started():
    """Stopping an inactive control is safe."""
    battery = SimpleNamespace(write=AsyncMock())
    control = ExternalControl(battery)
    await control.async_stop()
    assert not control.active
    assert control._task is None


async def test_stop_clears_normalized_limits():
    """Stopping control clears both limits and cancels the watchdog."""
    battery = SimpleNamespace(write=AsyncMock())
    control = ExternalControl(battery)
    await control.async_set_charging_power(250)
    await control.async_set_discharging_power(-250)
    assert control.active
    await control.async_stop()
    assert not control.active
    assert control._maximum_charging_power is None
    assert control._maximum_discharging_power is None
    assert control._task is None
