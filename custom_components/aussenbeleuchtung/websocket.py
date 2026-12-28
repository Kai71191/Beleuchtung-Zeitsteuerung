"""WebSocket-Befehle für die Oberfläche."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect

from .const import (
    CIRCUIT_MODES,
    DOMAIN,
    GROUP_MODES,
    DAY_SLOTS_SCHEMA,
    FADE_SCHEMA,
    GROUPS,
    GROUP_SEASON,
    LIGHT_SCHEMA,
    SCHEDULE_SCHEMA,
    SEASON_SCHEMA,
    SIGNAL_UPDATE,
    STARTS_SCHEMA,
)
from .manager import LightingManager


@callback
def async_register_commands(hass: HomeAssistant) -> None:
    """Befehle anmelden."""
    websocket_api.async_register_command(hass, ws_subscribe)
    websocket_api.async_register_command(hass, ws_update_group)
    websocket_api.async_register_command(hass, ws_update_circuit)
    websocket_api.async_register_command(hass, ws_switch)
    websocket_api.async_register_command(hass, ws_switch_group)
    websocket_api.async_register_command(hass, ws_update_motion)
    websocket_api.async_register_command(hass, ws_update_zone)


@callback
def _manager(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> LightingManager | None:
    entries = hass.config_entries.async_loaded_entries(DOMAIN)
    if entries:
        return entries[0].runtime_data
    connection.send_error(
        msg["id"], websocket_api.ERR_NOT_FOUND, "Integration ist nicht geladen"
    )
    return None


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/subscribe"})
@callback
def ws_subscribe(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Stand liefern und bei jeder Änderung erneut senden."""
    if not (manager := _manager(hass, connection, msg)):
        return

    @callback
    def push(manager: LightingManager) -> None:
        connection.send_message(
            websocket_api.event_message(msg["id"], manager.snapshot())
        )

    # Über den Dispatcher, damit die Anzeige auch ein Neuladen übersteht
    connection.subscriptions[msg["id"]] = async_dispatcher_connect(
        hass, SIGNAL_UPDATE, push
    )
    connection.send_result(msg["id"])
    push(manager)


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/update_group",
        vol.Required("group"): vol.In(GROUPS),
        vol.Optional("mode"): vol.In(GROUP_MODES),
        vol.Optional("season"): SEASON_SCHEMA,
        vol.Optional("fade"): FADE_SCHEMA,
        vol.Optional("soc_enabled"): bool,
        vol.Optional("soc_min"): vol.All(vol.Coerce(int), vol.Range(min=0, max=100)),
        vol.Optional("schedule"): SCHEDULE_SCHEMA,
    }
)
@websocket_api.async_response
async def ws_update_group(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Einen Bereich ändern."""
    if not (manager := _manager(hass, connection, msg)):
        return
    changes = {k: v for k, v in msg.items() if k not in ("id", "type", "group")}
    if "season" in changes and msg["group"] != GROUP_SEASON:
        connection.send_error(
            msg["id"],
            websocket_api.ERR_INVALID_FORMAT,
            "Einen Zeitraum gibt es nur für die Saisonbeleuchtung",
        )
        return
    await manager.async_update_group(msg["group"], changes)
    connection.send_result(msg["id"])


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/update_circuit",
        vol.Required("entity_id"): str,
        vol.Optional("mode"): vol.In(CIRCUIT_MODES),
        vol.Optional("name"): vol.Any(None, vol.All(str, vol.Length(max=60))),
        vol.Optional("light"): LIGHT_SCHEMA,
        vol.Optional("schedule"): SCHEDULE_SCHEMA,
    }
)
@websocket_api.async_response
async def ws_update_circuit(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Einen Lichtkreis ändern."""
    if not (manager := _manager(hass, connection, msg)):
        return
    if msg["entity_id"] not in manager.entity_ids:
        connection.send_error(
            msg["id"], websocket_api.ERR_NOT_FOUND, "Unbekannter Lichtkreis"
        )
        return
    changes = {k: v for k, v in msg.items() if k not in ("id", "type", "entity_id")}
    if "name" in changes:
        changes["name"] = (changes["name"] or "").strip() or None
    await manager.async_update_circuit(msg["entity_id"], changes)
    connection.send_result(msg["id"])


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/switch",
        vol.Required("entity_id"): str,
        vol.Required("on"): bool,
    }
)
@websocket_api.async_response
async def ws_switch(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Einen Lichtkreis von Hand schalten."""
    if not (manager := _manager(hass, connection, msg)):
        return
    if msg["entity_id"] not in manager.entity_ids:
        connection.send_error(
            msg["id"], websocket_api.ERR_NOT_FOUND, "Unbekannter Lichtkreis"
        )
        return
    await manager.async_manual(msg["entity_id"], msg["on"])
    connection.send_result(msg["id"])


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/switch_group",
        vol.Required("group"): vol.In(GROUPS),
        vol.Required("on"): bool,
    }
)
@websocket_api.async_response
async def ws_switch_group(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Alle Lampen eines Bereichs von Hand schalten."""
    if not (manager := _manager(hass, connection, msg)):
        return
    await manager.async_manual_group(msg["group"], msg["on"])
    connection.send_result(msg["id"])


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/update_motion",
        vol.Optional("mode"): vol.In(GROUP_MODES),
        vol.Optional("starts"): STARTS_SCHEMA,
        vol.Optional("fade"): FADE_SCHEMA,
        vol.Optional("permanent_hours"): vol.All(
            vol.Coerce(int), vol.Range(min=0, max=24)
        ),
    }
)
@websocket_api.async_response
async def ws_update_motion(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Betriebsart oder gemeinsame Zeitfenster der Melder ändern."""
    if not (manager := _manager(hass, connection, msg)):
        return
    changes = {k: v for k, v in msg.items() if k not in ("id", "type")}
    await manager.motion.async_update(changes)
    connection.send_result(msg["id"])


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/update_zone",
        vol.Required("zone"): str,
        vol.Optional("enabled"): bool,
        vol.Optional("lux_enabled"): bool,
        vol.Optional("lux_max"): vol.All(
            vol.Coerce(int), vol.Range(min=1, max=100000)
        ),
        vol.Optional("adjust"): bool,
        vol.Optional("permanent"): bool,
        vol.Optional("block_when"): vol.In(["on", "off"]),
        vol.Optional("starts"): vol.Any(None, STARTS_SCHEMA),
        vol.Optional("slots"): DAY_SLOTS_SCHEMA,
    }
)
@websocket_api.async_response
async def ws_update_zone(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Einen Bewegungsmelder ändern."""
    if not (manager := _manager(hass, connection, msg)):
        return
    if msg["zone"] not in manager.motion.zones:
        connection.send_error(
            msg["id"], websocket_api.ERR_NOT_FOUND, "Unbekannter Bewegungsmelder"
        )
        return
    changes = {k: v for k, v in msg.items() if k not in ("id", "type", "zone")}
    await manager.motion.async_update_zone(msg["zone"], changes)
    connection.send_result(msg["id"])
