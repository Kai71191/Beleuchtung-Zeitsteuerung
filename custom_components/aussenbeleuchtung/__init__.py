"""Zeitsteuerung für Außen- und Saisonbeleuchtung."""

from __future__ import annotations

from pathlib import Path

from homeassistant.components import panel_custom
from homeassistant.components.frontend import add_extra_js_url, async_remove_panel
from homeassistant.components.http import StaticPathConfig
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.storage import Store
from homeassistant.helpers.typing import ConfigType

from .const import DOMAIN, NAME, OLD_NAME, VERSION
from .manager import LightingConfigEntry, LightingManager
from .websocket import async_register_commands

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
PLATFORMS = [Platform.NUMBER, Platform.SELECT, Platform.SENSOR, Platform.SWITCH]
PANEL_KEY = f"{DOMAIN}_panel"
SCRIPT_URL = f"/{DOMAIN}_static/aussenbeleuchtung.js"


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Oberfläche und WebSocket-Befehle bereitstellen."""
    script = Path(__file__).parent / "frontend" / "aussenbeleuchtung.js"
    await hass.http.async_register_static_paths(
        [StaticPathConfig(SCRIPT_URL, str(script), False)]
    )
    add_extra_js_url(hass, f"{SCRIPT_URL}?v={VERSION}")
    async_register_commands(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: LightingConfigEntry) -> bool:
    """Integration starten."""
    if entry.title == OLD_NAME:
        # Bis 1.4.1 hieß die Integration anders; eigene Titel bleiben unberührt.
        hass.config_entries.async_update_entry(entry, title=NAME)
    manager = LightingManager(hass, entry)
    await manager.async_setup()
    entry.runtime_data = manager
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    if not hass.data.get(PANEL_KEY):
        hass.data[PANEL_KEY] = True
        await panel_custom.async_register_panel(
            hass,
            frontend_url_path=DOMAIN,
            webcomponent_name="aussenbeleuchtung-panel",
            sidebar_title=NAME,
            sidebar_icon="mdi:outdoor-lamp",
            module_url=f"{SCRIPT_URL}?v={VERSION}",
        )
    return True


async def _async_reload(hass: HomeAssistant, entry: LightingConfigEntry) -> None:
    """Nach geänderter Auswahl oder neuem Bewegungsmelder neu laden."""
    await hass.config_entries.async_reload(entry.entry_id)


def _remove_panel(hass: HomeAssistant) -> None:
    """Ansicht abmelden. Beim bloßen Neuladen bleibt sie offen stehen."""
    if hass.data.pop(PANEL_KEY, None):
        async_remove_panel(hass, DOMAIN)


async def async_unload_entry(hass: HomeAssistant, entry: LightingConfigEntry) -> bool:
    """Integration beenden."""
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    if entry.disabled_by:
        _remove_panel(hass)
    await entry.runtime_data.async_unload()
    return True


async def async_remove_entry(hass: HomeAssistant, entry: LightingConfigEntry) -> None:
    """Ansicht und gespeicherte Zeiten beim Löschen der Integration entfernen."""
    _remove_panel(hass)
    await Store(hass, 1, DOMAIN).async_remove()
