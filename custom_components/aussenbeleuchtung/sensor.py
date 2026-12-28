"""Nächste Schaltung je Bereich."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .entity import LightingEntity
from .manager import LightingConfigEntry


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LightingConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Entitäten anlegen."""
    manager = entry.runtime_data
    async_add_entities(
        NextSwitchSensor(manager, group, "next_switch")
        for group in manager.active_groups
    )


class NextSwitchSensor(LightingEntity, SensorEntity):
    """Zeitpunkt der nächsten Schaltung."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP

    @property
    def native_value(self) -> datetime | None:
        """Zeitpunkt."""
        upcoming = self.manager.next_of(self.area)
        return upcoming["at"] if upcoming else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Welche Kreise dann geschaltet werden."""
        upcoming = self.manager.next_of(self.area) or {}
        return {
            "schaltet_ein": upcoming.get("on", []),
            "schaltet_aus": upcoming.get("off", []),
        }
