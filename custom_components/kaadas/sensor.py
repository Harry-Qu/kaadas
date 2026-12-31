# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 lin (MF-142)
# See LICENSE and NOTICE for license and attribution details.
from __future__ import annotations

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import PERCENTAGE
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .runtime import device_info


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    data = hass.data[DOMAIN][entry.entry_id]
    entities = [
        KaadasAlarmSensor(data["alarm"], entry),
        KaadasLockEventSensor(data["lock_event"], entry),
        KaadasDoorbellSensor(data["doorbell"], entry),
        KaadasBatterySensor(data["device_info"], entry),
        KaadasWifiSensor(data["device_info"], entry),
        KaadasOpenCountSensor(data["device_info"], entry),
        KaadasLockNameSensor(data["device_info"], entry),
        KaadasAdminSensor(data["device_info"], entry),
    ]
    async_add_entities(entities)

    # The first refresh may fail or omit battery details. Discover both slots
    # together on the first dual-battery response, once per config entry.
    info = data["device_info"]
    added = False

    @callback
    def async_discover_batteries() -> None:
        nonlocal added
        if added or not info.last_update_success:
            return
        levels = info.data.get("battery_levels", ())
        if len(levels) == 2 and any(level is not None for level in levels):
            async_add_entities(KaadasBatterySlotSensor(info, entry, i) for i in range(2))
            added = True

    async_discover_batteries()
    if not added:
        entry.async_on_unload(info.async_add_listener(async_discover_batteries))


class KaadasCoordinatorSensor(CoordinatorEntity):
    def __init__(self, coordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._entry = entry

    @property
    def should_poll(self) -> bool:
        return False

    @property
    def device_info(self):
        return device_info(self.hass, self._entry)


class KaadasLockEventSensor(KaadasCoordinatorSensor, SensorEntity):
    _attr_name = "上次开锁方式"
    _attr_icon = "mdi:lock"

    def __init__(self, coordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry)

    @property
    def unique_id(self) -> str:
        return f"{self._entry.entry_id}_lock_event"

    @property
    def native_value(self):
        return self.coordinator.data.get("last_text_content")

    @property
    def extra_state_attributes(self):
        return {
            "time": self.coordinator.data.get("last_time"),
            "pwd_num": self.coordinator.data.get("last_pwd_num"),
            "pwd_nickname": self.coordinator.data.get("last_pwd_nickname"),
        }


class KaadasDoorbellSensor(KaadasCoordinatorSensor, SensorEntity):
    _attr_name = "门铃记录"
    _attr_icon = "mdi:doorbell"

    def __init__(self, coordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry)

    @property
    def unique_id(self) -> str:
        return f"{self._entry.entry_id}_doorbell"

    @property
    def native_value(self):
        return self.coordinator.data.get("text_content")

    @property
    def extra_state_attributes(self):
        return {
            "time": self.coordinator.data.get("time"),
            "event_id": self.coordinator.data.get("event_id"),
            "thumb_url": self.coordinator.data.get("thumb_url"),
        }


class KaadasBatterySensor(KaadasCoordinatorSensor, SensorEntity):
    _attr_name = "电量"
    _attr_icon = "mdi:battery"
    _attr_native_unit_of_measurement = "%"

    def __init__(self, coordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry)

    @property
    def unique_id(self) -> str:
        return f"{self._entry.entry_id}_battery"

    @property
    def native_value(self):
        return self.coordinator.data.get("power")


class KaadasBatterySlotSensor(KaadasCoordinatorSensor, SensorEntity):
    """Battery percentage for one slot of a dual-battery lock."""

    _attr_device_class = SensorDeviceClass.BATTERY
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = PERCENTAGE

    def __init__(self, coordinator, entry: ConfigEntry, index: int) -> None:
        super().__init__(coordinator, entry)
        self._index = index
        self._attr_name = f"电池 {index + 1}"
        self._attr_unique_id = f"{entry.entry_id}_battery_{index + 1}"

    @property
    def suggested_object_id(self) -> str:
        """Reuse the legacy REST entity IDs when they are free."""
        return f"kaadas_battery{self._index + 1}"

    @property
    def native_value(self) -> int | float | None:
        levels = self.coordinator.data.get("battery_levels", ())
        return levels[self._index] if self._index < len(levels) else None

    @property
    def available(self) -> bool:
        return super().available and self.native_value is not None


class KaadasWifiSensor(KaadasCoordinatorSensor, SensorEntity):
    _attr_name = "WiFi名称"
    _attr_icon = "mdi:wifi"

    def __init__(self, coordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry)

    @property
    def unique_id(self) -> str:
        return f"{self._entry.entry_id}_wifi"

    @property
    def native_value(self):
        return self.coordinator.data.get("wifi_name")


class KaadasOpenCountSensor(KaadasCoordinatorSensor, SensorEntity):
    _attr_name = "开锁计数"
    _attr_icon = "mdi:counter"

    def __init__(self, coordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry)

    @property
    def unique_id(self) -> str:
        return f"{self._entry.entry_id}_open_count"

    @property
    def native_value(self):
        return self.coordinator.data.get("open_count")


class KaadasLockNameSensor(KaadasCoordinatorSensor, SensorEntity):
    _attr_name = "门锁名称"
    _attr_icon = "mdi:lock"

    def __init__(self, coordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry)

    @property
    def unique_id(self) -> str:
        return f"{self._entry.entry_id}_lock_name"

    @property
    def native_value(self):
        return self.coordinator.data.get("lock_nickname")


class KaadasAdminSensor(KaadasCoordinatorSensor, SensorEntity):
    _attr_name = "管理员"
    _attr_icon = "mdi:account"

    def __init__(self, coordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry)

    @property
    def unique_id(self) -> str:
        return f"{self._entry.entry_id}_admin"

    @property
    def native_value(self):
        return self.coordinator.data.get("admin_name")


class KaadasAlarmSensor(KaadasCoordinatorSensor, SensorEntity):
    _attr_name = "预警信息"
    _attr_icon = "mdi:alert"

    @property
    def unique_id(self):
        return f"{self._entry.entry_id}_alarm"

    @property
    def native_value(self):
        return (self.coordinator.data.get("text_content") or "无预警信息")[:255]

    @property
    def extra_state_attributes(self):
        return dict(self.coordinator.data)
