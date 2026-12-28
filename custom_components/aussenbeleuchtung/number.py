"""Mindest-Ladestand je Bereich."""

from __future__ import annotations

from homeassistant.components.number import NumberEntity
from homeassistant.const import PERCENTAGE
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .entity import LightingEntity
from .manager import LightingConfigEntry


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LightingConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Entitäten anlegen, wenn ein Akku-Sensor gewählt ist."""
    manager = entry.runtime_data
    if manager.soc_entity:
        async_add_entities(
            SocMinimum(manager, group, "soc_min") for group in manager.active_groups
        )


class SocMinimum(LightingEntity, NumberEntity):
    """Unter diesem Ladestand bleibt es morgens dunkel."""

    _attr_native_min_value = 0
    _attr_native_max_value = 100
    _attr_native_step = 1
    _attr_native_unit_of_measurement = PERCENTAGE

    @property
    def native_value(self) -> int:
        """Eingestellte Grenze."""
        return self.config["soc_min"]

    async def async_set_native_value(self, value: float) -> None:
        """Grenze ändern."""
        await self.manager.async_update_group(self.area, {"soc_min": int(value)})
