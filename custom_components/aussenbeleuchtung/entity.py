"""Gemeinsame Basis der Entitäten."""

from __future__ import annotations

from typing import Any

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity import Entity

from .const import DOMAIN, GROUP_NAMES
from .manager import LightingManager


class LightingEntity(Entity):
    """Entität eines Bereichs."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, manager: LightingManager, group: str, key: str) -> None:
        """Initialisieren."""
        self.manager = manager
        self.area = group
        self._attr_translation_key = key
        self._attr_unique_id = f"{group}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, group)},
            name=GROUP_NAMES[group],
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def config(self) -> dict[str, Any]:
        """Einstellungen des Bereichs."""
        return self.manager.groups[self.area]

    async def async_added_to_hass(self) -> None:
        """Bei Änderungen aktualisieren."""
        self.async_on_remove(
            self.manager.async_add_listener(self.async_write_ha_state)
        )


class MotionEntity(Entity):
    """Entität der Bewegungssteuerung, wahlweise für einen einzelnen Melder."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(
        self, manager: LightingManager, key: str, zone_id: str | None = None
    ) -> None:
        """Initialisieren."""
        self.manager = manager
        self.motion = manager.motion
        self.zone_id = zone_id
        self._attr_translation_key = key
        self._attr_unique_id = f"{zone_id or 'motion'}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, zone_id or "motion")},
            name=self.motion.zones[zone_id].name if zone_id else "Bewegungsmelder",
            entry_type=DeviceEntryType.SERVICE,
        )

    async def async_added_to_hass(self) -> None:
        """Bei Änderungen aktualisieren."""
        self.async_on_remove(
            self.manager.async_add_listener(self.async_write_ha_state)
        )
