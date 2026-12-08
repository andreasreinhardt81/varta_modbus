"""Tests for VARTA Modbus number entities and corrected power limits."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from custom_components.varta_modbus.number import (
    NUMBERS,
    VartaNumber,
    VartaNumberDescription,
    async_setup_entry,
)

DOMAIN = "varta_modbus"


def _create_device():
    """Create a device with mock external control methods."""
    return SimpleNamespace(
        identity=SimpleNamespace(serial_number="VARTA123", software="1.0.0"),
        battery=SimpleNamespace(
            maximum_discharging_power=-4000,
            maximum_charging_power=3500,
        ),
        external_control=SimpleNamespace(
            async_set_discharging_power=AsyncMock(),
            async_set_charging_power=AsyncMock(),
        ),
    )


def _create_coordinator(device):
    """Create a fake coordinator."""
    return SimpleNamespace(device=device, async_request_refresh=AsyncMock())


def _create_number(key: str):
    """Create a number entity without adding it to Home Assistant."""
    device = _create_device()
    description = next(item for item in NUMBERS if item.key == key)
    coordinator = _create_coordinator(device)
    entry = SimpleNamespace(entry_id="test_entry")
    return VartaNumber(coordinator, entry, description), coordinator, device


def test_maximum_discharging_power_value():
    """Test reported discharge power."""
    entity, _, _ = _create_number("maximum_discharging_power")
    assert entity.native_value == -4000.0


def test_maximum_charging_power_value():
    """Test reported charge power."""
    entity, _, _ = _create_number("maximum_charging_power")
    assert entity.native_value == 3500.0


def test_unique_id():
    """Test unique ID generation."""
    entity, _, _ = _create_number("maximum_charging_power")
    assert entity.unique_id == "VARTA123_maximum_charging_power"


def test_device_info():
    """Test device metadata."""
    entity, _, _ = _create_number("maximum_charging_power")
    assert entity.device_info["manufacturer"] == "VARTA"
    assert entity.device_info["serial_number"] == "VARTA123"


def test_number_limits():
    """Test number entity UI limits and increments."""
    discharge, charge = NUMBERS
    assert discharge.native_min_value == -4000
    assert discharge.native_max_value == 0
    assert discharge.native_step == 1
    assert charge.native_min_value == 0
    assert charge.native_max_value == 4000
    assert charge.native_step == 1


@pytest.mark.parametrize("value", [-4000, -2000, -501, -500, 0])
async def test_valid_discharging_power(value):
    """Valid discharge values are forwarded without modification."""
    entity, coordinator, device = _create_number("maximum_discharging_power")
    await entity.async_set_native_value(value)
    setter = device.external_control.async_set_discharging_power
    setter.assert_awaited_once_with(value)
    device.external_control.async_set_charging_power.assert_not_awaited()
    coordinator.async_request_refresh.assert_awaited_once()


@pytest.mark.parametrize("value", [0, 500, 501, 2000, 4000])
async def test_valid_charging_power(value):
    """Valid charging values are forwarded without modification."""
    entity, coordinator, device = _create_number("maximum_charging_power")
    await entity.async_set_native_value(value)
    setter = device.external_control.async_set_charging_power
    setter.assert_awaited_once_with(value)
    device.external_control.async_set_discharging_power.assert_not_awaited()
    coordinator.async_request_refresh.assert_awaited_once()


@pytest.mark.parametrize(
    ("key", "requested", "expected"),
    [
        ("maximum_charging_power", 1, 0),
        ("maximum_charging_power", 100, 0),
        ("maximum_charging_power", 101, 500),
        ("maximum_charging_power", 250, 500),
        ("maximum_charging_power", 499, 500),
        ("maximum_discharging_power", -1, 0),
        ("maximum_discharging_power", -100, 0),
        ("maximum_discharging_power", -101, -500),
        ("maximum_discharging_power", -250, -500),
        ("maximum_discharging_power", -499, -500),
    ],
)
async def test_invalid_power_is_corrected_and_notified(
    hass, key, requested, expected
):
    """Invalid input is corrected before writing and creates a UI notice."""
    entity, coordinator, device = _create_number(key)
    entity.hass = hass
    language = hass.config.language
    prefix = f"component.{DOMAIN}."
    translated = {
        prefix + "exceptions.power_adjusted.message": (
            "Adjusted {power_type}: {requested} W to {corrected} W"
        ),
        prefix + "common.charging_power_label": "charging power",
        prefix + "common.discharging_power_label": "discharging power",
        prefix + "common.power_adjusted_title": "VARTA adjusted",
    }

    async def fake_translations(_hass, lang, category, integrations):
        assert lang == language
        assert integrations == {DOMAIN}
        return {
            key: text
            for key, text in translated.items()
            if f".{category}." in key
        }

    with (
        patch(
            "custom_components.varta_modbus.number.async_get_translations",
            side_effect=fake_translations,
        ),
        patch(
            "custom_components.varta_modbus.number."
            "persistent_notification.async_create"
        ) as notify,
    ):
        await entity.async_set_native_value(requested)

    setter = (
        device.external_control.async_set_charging_power
        if "charging_power" in key and "discharging" not in key
        else device.external_control.async_set_discharging_power
    )
    setter.assert_awaited_once_with(expected)
    coordinator.async_request_refresh.assert_awaited_once()
    notify.assert_called_once()
    args, kwargs = notify.call_args
    assert args[0] is hass
    assert str(requested) in args[1]
    assert str(expected) in args[1]
    assert kwargs["title"] == "VARTA adjusted"
    assert kwargs["notification_id"] == f"{DOMAIN}_{key}_adjusted"


async def test_translation_falls_back_to_english(hass):
    """Missing localized strings fall back to English."""
    entity, _, _ = _create_number("maximum_charging_power")
    entity.hass = hass
    prefix = f"component.{DOMAIN}."

    async def translations(_hass, language, category, integrations):
        assert integrations == {DOMAIN}
        if language != "en":
            return {}
        if category == "exceptions":
            return {
                prefix + "exceptions.power_adjusted.message": (
                    "Adjusted {power_type}: {requested} to {corrected}"
                )
            }
        return {
            prefix + "common.charging_power_label": "charging power",
            prefix + "common.power_adjusted_title": "VARTA adjusted",
        }

    with (
        patch.object(hass.config, "language", "de"),
        patch(
            "custom_components.varta_modbus.number.async_get_translations",
            side_effect=translations,
        ),
        patch(
            "custom_components.varta_modbus.number."
            "persistent_notification.async_create"
        ) as notify,
    ):
        await entity.async_set_native_value(250)

    assert "charging power" in notify.call_args.args[1]
    assert "500" in notify.call_args.args[1]


async def test_unsupported_field_does_not_write_or_refresh():
    """Unknown field is ignored without calling external control."""
    device = _create_device()
    coordinator = _create_coordinator(device)
    description = VartaNumberDescription(key="unknown", field="unknown")
    entity = VartaNumber(
        coordinator, SimpleNamespace(entry_id="test_entry"), description
    )
    await entity.async_set_native_value(100)
    device.external_control.async_set_charging_power.assert_not_awaited()
    device.external_control.async_set_discharging_power.assert_not_awaited()
    coordinator.async_request_refresh.assert_not_awaited()


async def test_async_setup_entry(hass):
    """Test platform setup creates both number entities."""
    coordinator = _create_coordinator(_create_device())
    entry = SimpleNamespace(
        entry_id="test_entry",
        runtime_data=SimpleNamespace(coordinator=coordinator),
    )
    added_entities = []
    await async_setup_entry(hass, entry, added_entities.extend)
    assert len(added_entities) == len(NUMBERS)
    assert {item.entity_description.key for item in added_entities} == {
        "maximum_discharging_power",
        "maximum_charging_power",
    }
