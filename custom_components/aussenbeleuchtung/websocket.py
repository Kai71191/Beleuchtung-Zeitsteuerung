"""WebSocket-Befehle für die Oberfläche."""

from __future__ import annotations

from types import MappingProxyType
from typing import Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigSubentry
from homeassistant.const import CONF_NAME
from homeassistant.core import HomeAssistant, callback, split_entity_id
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_connect

from .const import (
    CIRCUIT_MODES,
    CONF_BATTERY,
    CONF_BLOCKER,
    CONF_EXTRA_MOTION,
    CONF_LAMPS,
    CONF_LUX,
    CONF_MOTION,
    CONF_SENSITIVITY,
    DOMAIN,
    DOMAINS,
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
    SUBENTRY_MOTION,
)
from .lookup import siblings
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
    websocket_api.async_register_command(hass, ws_set_lamps)
    websocket_api.async_register_command(hass, ws_suggest)
    websocket_api.async_register_command(hass, ws_save_zone)
    websocket_api.async_register_command(hass, ws_remove_zone)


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


# ------------------------------------------- Lampen und Melder verwalten
# Diese Befehle ändern die Einrichtung und sind deshalb Administratoren
# vorbehalten. Der Update-Listener lädt die Integration danach neu.


def _entity_of(field: str) -> vol.All:
    """Entität einer Art, die in diesem Feld erlaubt ist."""

    def check(value: str) -> str:
        if split_entity_id(value)[0] not in DOMAINS[field]:
            raise vol.Invalid(f"{value} passt hier nicht")
        return value

    return vol.All(str, vol.Match(r"^[a-z0-9_]+\.[a-z0-9_]+$"), check)


def _own_entity(hass: HomeAssistant, entity_ids: list[str]) -> str | None:
    """Schalter dieser Integration dürfen sich nicht selbst schalten."""
    registry = er.async_get(hass)
    return next(
        (
            eid
            for eid in entity_ids
            if (item := registry.async_get(eid)) and item.platform == DOMAIN
        ),
        None,
    )


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/set_lamps",
        vol.Required("group"): vol.In(GROUPS),
        vol.Required("entity_ids"): vol.All([_entity_of(CONF_LAMPS)], vol.Unique()),
    }
)
@websocket_api.require_admin
@callback
def ws_set_lamps(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Lampen eines Bereichs festlegen."""
    if not (manager := _manager(hass, connection, msg)):
        return
    group, lamps = msg["group"], msg["entity_ids"]
    taken = {
        eid for other in GROUPS if other != group for eid in manager.members[other]
    }
    problem = None
    if both := taken & set(lamps):
        problem = f"Schon im anderen Bereich: {', '.join(sorted(both))}"
    elif own := _own_entity(hass, lamps):
        problem = f"{own} gehört zu dieser Integration"
    if problem:
        connection.send_error(msg["id"], websocket_api.ERR_INVALID_FORMAT, problem)
        return
    hass.config_entries.async_update_entry(
        manager.entry, options={**manager.entry.options, group: lamps}
    )
    connection.send_result(msg["id"])


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/suggest",
        vol.Required("motion"): _entity_of(CONF_MOTION),
    }
)
@websocket_api.require_admin
@callback
def ws_suggest(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Lux, Batterie und Empfindlichkeit desselben Geräts vorschlagen."""
    connection.send_result(msg["id"], siblings(hass, msg["motion"]))


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/save_zone",
        vol.Optional("zone"): str,
        vol.Required(CONF_NAME): vol.All(
            str, vol.Strip, vol.Length(min=1, max=60)
        ),
        vol.Required(CONF_MOTION): _entity_of(CONF_MOTION),
        vol.Required(CONF_LAMPS): vol.All(
            [_entity_of(CONF_LAMPS)], vol.Length(min=1), vol.Unique()
        ),
        vol.Optional(CONF_EXTRA_MOTION): [_entity_of(CONF_EXTRA_MOTION)],
        vol.Optional(CONF_LUX): _entity_of(CONF_LUX),
        vol.Optional(CONF_BATTERY): _entity_of(CONF_BATTERY),
        vol.Optional(CONF_SENSITIVITY): _entity_of(CONF_SENSITIVITY),
        vol.Optional(CONF_BLOCKER): _entity_of(CONF_BLOCKER),
    }
)
@websocket_api.require_admin
@callback
def ws_save_zone(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Bewegungsmelder anlegen oder ändern."""
    if not (manager := _manager(hass, connection, msg)):
        return
    if own := _own_entity(hass, msg[CONF_LAMPS]):
        connection.send_error(
            msg["id"],
            websocket_api.ERR_INVALID_FORMAT,
            f"{own} gehört zu dieser Integration",
        )
        return
    data = {k: v for k, v in msg.items() if k not in ("id", "type", "zone", CONF_NAME)}
    extra = [e for e in data.pop(CONF_EXTRA_MOTION, []) if e != msg[CONF_MOTION]]
    if extra:
        data[CONF_EXTRA_MOTION] = list(dict.fromkeys(extra))
    if "zone" in msg:
        if msg["zone"] not in manager.motion.zones:
            connection.send_error(
                msg["id"], websocket_api.ERR_NOT_FOUND, "Unbekannter Bewegungsmelder"
            )
            return
        zone_id = msg["zone"]
        hass.config_entries.async_update_subentry(
            manager.entry,
            manager.entry.subentries[zone_id],
            title=msg[CONF_NAME],
            data=data,
        )
    else:
        subentry = ConfigSubentry(
            data=MappingProxyType(data),
            subentry_type=SUBENTRY_MOTION,
            title=msg[CONF_NAME],
            unique_id=None,
        )
        zone_id = subentry.subentry_id
        hass.config_entries.async_add_subentry(manager.entry, subentry)
    connection.send_result(msg["id"], {"zone": zone_id})


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/remove_zone",
        vol.Required("zone"): str,
    }
)
@websocket_api.require_admin
@callback
def ws_remove_zone(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Bewegungsmelder löschen."""
    if not (manager := _manager(hass, connection, msg)):
        return
    if msg["zone"] not in manager.motion.zones:
        connection.send_error(
            msg["id"], websocket_api.ERR_NOT_FOUND, "Unbekannter Bewegungsmelder"
        )
        return
    hass.config_entries.async_remove_subentry(manager.entry, msg["zone"])
    connection.send_result(msg["id"])
