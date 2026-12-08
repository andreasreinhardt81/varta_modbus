"""VARTA external battery power control."""

import asyncio
import logging

from .model import Battery

_LOGGER = logging.getLogger(__name__)
REFRESH_INTERVAL = 60.0


def normalize_discharging_power(value: int) -> int:
    """Return a supported discharge limit: 0 W or at most -500 W."""
    value = int(value)
    if -500 < value < 0:
        return 0 if value >= -100 else -500
    return value


def normalize_charging_power(value: int) -> int:
    """Return a supported charge limit: 0 W or at least 500 W."""
    value = int(value)
    if 0 < value < 500:
        return 0 if value <= 100 else 500
    return value


class ExternalControl:
    """Maintain VARTA external battery power limits."""

    def __init__(self, battery: Battery) -> None:
        """Initialize external control."""
        self._battery = battery
        self._maximum_discharging_power: int | None = None
        self._maximum_charging_power: int | None = None
        self._task: asyncio.Task[None] | None = None
        self._lock = asyncio.Lock()

    @property
    def active(self) -> bool:
        """Return whether external control is active."""
        return (
            self._maximum_discharging_power is not None
            or self._maximum_charging_power is not None
        )

    async def async_set_discharging_power(self, value: int) -> None:
        """Set and maintain a valid maximum discharge power."""
        value = normalize_discharging_power(value)
        async with self._lock:
            await self._battery.write("maximum_discharging_power", value)
            self._maximum_discharging_power = value
            self._ensure_watchdog()

    async def async_set_charging_power(self, value: int) -> None:
        """Set and maintain a valid maximum charge power."""
        value = normalize_charging_power(value)
        async with self._lock:
            await self._battery.write("maximum_charging_power", value)
            self._maximum_charging_power = value
            self._ensure_watchdog()

    def _ensure_watchdog(self) -> None:
        """Start the watchdog if it is not already running."""
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._async_watchdog())

    async def _async_watchdog(self) -> None:
        """Refresh active VARTA limits before the timeout expires."""
        while self.active:
            try:
                await asyncio.sleep(REFRESH_INTERVAL)
                async with self._lock:
                    if self._maximum_discharging_power is not None:
                        await self._battery.write(
                            "maximum_discharging_power",
                            self._maximum_discharging_power,
                        )
                    if self._maximum_charging_power is not None:
                        await self._battery.write(
                            "maximum_charging_power",
                            self._maximum_charging_power,
                        )
            except asyncio.CancelledError:
                raise
            except Exception:
                _LOGGER.exception("Failed to refresh VARTA external power limits")

    async def async_stop(self) -> None:
        """Stop the VARTA external-control watchdog."""
        self._maximum_discharging_power = None
        self._maximum_charging_power = None
        if self._task is None:
            return
        self._task.cancel()
        try:
            await self._task
        except asyncio.CancelledError:
            pass
        self._task = None
