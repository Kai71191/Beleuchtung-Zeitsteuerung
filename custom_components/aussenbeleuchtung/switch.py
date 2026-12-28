"""Schalter je Bereich: alle Lampen und Akku-Bedingung."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import STATE_ON, STATE_UNAVAILABLE
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_track_state_change_event

from .entity import LightingEntity, MotionEntity
from .manager import LightingConfigEntry, LightingManager


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LightingConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Entitäten anlegen; die Akku-Bedingung nur mit gewähltem Sensor."""
    manager = entry.runtime_data
    async_add_entities(
        AllLightsSwitch(manager, group, "all_lights")
        for group in manager.active_groups
    )
    for zone_id in manager.motion.zones:
        async_add_entities(
            [
                ZoneSwitch(manager, "zone_enabled", "enabled", zone_id),
                ZoneSwitch(manager, "permanent", "permanent", zone_id),
            ],
            config_subentry_id=zone_id,
        )
    if manager.soc_entity:
        async_add_entities(
            SocSwitch(manager, group, "soc_enabled") for group in manager.active_groups
        )


class AllLightsSwitch(LightingEntity, SwitchEntity):
    """Alle Lampen eines Bereichs. An, sobald mindestens eine leuchtet."""

    def _states(self) -> list[str]:
        return [
            state.state
            for eid in self.manager.members[self.area]
            if (state := self.hass.states.get(eid))
        ]

    @property
    def available(self) -> bool:
        """Ob mindestens eine Lampe erreichbar ist."""
        return any(state != STATE_UNAVAILABLE for state in self._states())

    @property
    def is_on(self) -> bool:
        """Ob mindestens eine Lampe leuchtet."""
        return STATE_ON in self._states()

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Alle Lampen einschalten."""
        await self.manager.async_manual_group(self.area, True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Alle Lampen ausschalten."""
        await self.manager.async_manual_group(self.area, False)

    async def async_added_to_hass(self) -> None:
        """Den Lampen folgen."""
        await super().async_added_to_hass()
        self.async_on_remove(
            async_track_state_change_event(
                self.hass, self.manager.members[self.area], self._lamp_changed
            )
        )

    @callback
    def _lamp_changed(self, _event: Event) -> None:
        self.async_write_ha_state()


class SocSwitch(LightingEntity, SwitchEntity):
    """Morgens bei niedrigem Akku aus lassen."""

    @property
    def is_on(self) -> bool:
        """Ob die Bedingung aktiv ist."""
        return self.config["soc_enabled"]

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Bedingung aktivieren."""
        await self.manager.async_update_group(self.area, {"soc_enabled": True})

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Bedingung abschalten."""
        await self.manager.async_update_group(self.area, {"soc_enabled": False})


class ZoneSwitch(MotionEntity, SwitchEntity):
    """Bewegungsmelder aktivieren oder sein Dauerlicht schalten."""

    def __init__(
        self, manager: LightingManager, key: str, setting: str, zone_id: str
    ) -> None:
        """Initialisieren."""
        super().__init__(manager, key, zone_id)
        self._setting = setting

    @property
    def is_on(self) -> bool:
        """Aktuelle Einstellung."""
        return self.motion.zones[self.zone_id].settings[self._setting]

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Einschalten."""
        await self.motion.async_update_zone(self.zone_id, {self._setting: True})

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Ausschalten."""
        await self.motion.async_update_zone(self.zone_id, {self._setting: False})
