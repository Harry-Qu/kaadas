# SPDX-License-Identifier: AGPL-3.0-only
"""Test battery discovery with Home Assistant and simulated device responses."""
from __future__ import annotations

import asyncio
import unittest
from unittest.mock import AsyncMock, Mock, patch

try:
    import homeassistant
except ModuleNotFoundError:
    homeassistant = None
else:
    from custom_components.kaadas import sensor
    from custom_components.kaadas.coordinator import DeviceInfoCoordinator


@unittest.skipIf(homeassistant is None, "Requires Home Assistant")
class TestBatterySensors(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.hass = Mock(loop=asyncio.get_running_loop(), data={})
        self.entry = Mock(entry_id="front", data={}, options={})
        self.api = Mock(wifi_sn="selected", async_post=AsyncMock())
        with patch("homeassistant.helpers.frame.report_usage"):
            self.info = DeviceInfoCoordinator(self.hass, self.entry, self.api, 14400)
        self.addAsyncCleanup(self.info.async_shutdown)
        self.hass.data["kaadas"] = {"front": {
            "device_info": self.info, "alarm": Mock(), "doorbell": Mock(), "lock_event": Mock(),
        }}
        self.entities = []

    async def refresh(self, batteries):
        self.api.async_post.return_value = {"data": {"wifiList": [
            {"wifiSN": "other", "battery": [{"power": 1}, {"power": 2}]},
            {"wifiSN": "selected", "power": 48, "battery": batteries},
        ]}}
        with patch("homeassistant.helpers.device_registry.async_get") as registry:
            registry.return_value.async_get_device_by_identifier.return_value = None
            await self.info.async_refresh()
        self.assertTrue(self.info.last_update_success)

    async def setup_sensors(self):
        await sensor.async_setup_entry(self.hass, self.entry, self.entities.extend)

    def slots(self):
        return [e for e in self.entities if isinstance(e, sensor.KaadasBatterySlotSensor)]

    async def test_selected_lock_and_original_sensor(self):
        await self.refresh([{"power": "0"}, {"power": 83}])
        await self.setup_sensors()
        self.api.async_post.assert_awaited_once()
        original, = [e for e in self.entities if isinstance(e, sensor.KaadasBatterySensor)]
        self.assertEqual((original.unique_id, original.native_value), ("front_battery", 48))
        first, second = self.slots()
        self.assertEqual([first.unique_id, second.unique_id], ["front_battery_1", "front_battery_2"])
        self.assertEqual(first.suggested_object_id, "kaadas_battery1")
        self.assertEqual(second.suggested_object_id, "kaadas_battery2")
        self.assertEqual([first.native_value, second.native_value], [0, 83])
        self.assertTrue(first.available)
        self.assertEqual(first.device_class, "battery")
        self.assertEqual(first.native_unit_of_measurement, "%")

    async def test_late_discovery_and_unload(self):
        self.info.last_update_success = False
        await self.setup_sensors()
        await self.refresh(None)
        await self.refresh([{"power": 80}])
        self.assertFalse(self.slots())
        await self.refresh([{"power": 80}, {"power": 70}])
        await self.refresh([{"power": 79}, {"power": 69}])
        self.assertEqual([e.native_value for e in self.slots()], [79, 69])
        self.entry.async_on_unload.assert_called_once()
        self.entry.async_on_unload.call_args.args[0]()

    async def test_missing_and_recovered_readings(self):
        await self.refresh([None, {"power": 90}])
        await self.setup_sensors()
        first, second = self.slots()
        self.assertFalse(first.available)
        self.assertEqual(second.native_value, 90)
        await self.refresh([{"power": 99}])
        self.assertTrue(first.available)
        self.assertFalse(second.available)
        await self.refresh(None)
        self.assertFalse(first.available or second.available)
        await self.refresh([{"power": 98}, {"power": 88}])
        self.assertTrue(first.available and second.available)
        self.info.last_update_success = False
        self.assertFalse(first.available or second.available)
