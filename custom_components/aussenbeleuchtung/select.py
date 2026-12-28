"""Betriebsart je Bereich."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import GROUP_MODES
from .entity import LightingEntity, MotionEntity
from .manager import LightingConfigEntry


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LightingConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Entitäten anlegen."""
    manager = entry.runtime_data
    async_add_entities(
        ModeSelect(manager, group, "mode") for group in manager.active_groups
    )
    if manager.motion.zones:
        async_add_entities([MotionModeSelect(manager, "mode")])


class ModeSelect(LightingEntity, SelectEntity):
    """Automatik oder Aus."""

    _attr_options = GROUP_MODES

    @property
    def current_option(self) -> str:
        """Aktuelle Betriebsart."""
        return self.config["mode"]

    async def async_select_option(self, option: str) -> None:
        """Betriebsart wählen."""
        await self.manager.async_update_group(self.area, {"mode": option})


class MotionModeSelect(MotionEntity, SelectEntity):
    """Alle Bewegungsmelder: Automatik oder Aus."""

    _attr_options = GROUP_MODES

    @property
    def current_option(self) -> str:
        """Aktuelle Betriebsart."""
        return self.motion.config["mode"]

    async def async_select_option(self, option: str) -> None:
        """Betriebsart wählen."""
        await self.motion.async_update({"mode": option})
