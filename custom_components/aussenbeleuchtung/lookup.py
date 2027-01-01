"""Zusammengehörige Sensoren finden."""

from __future__ import annotations

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .const import CONF_BATTERY, CONF_LUX, CONF_SENSITIVITY


def siblings(hass: HomeAssistant, motion: str) -> dict[str, str]:
    """Lux, Batterie und Empfindlichkeit am selben Gerät finden."""
    registry = er.async_get(hass)
    source = registry.async_get(motion)
    if source is None or source.device_id is None:
        return {}
    found: dict[str, str] = {}
    for item in er.async_entries_for_device(registry, source.device_id):
        kind = item.device_class or item.original_device_class
        text = f"{item.entity_id} {item.original_name} {item.translation_key}".lower()
        if item.domain == "sensor" and kind == "illuminance":
            found.setdefault(CONF_LUX, item.entity_id)
        elif item.domain == "sensor" and kind == "battery":
            found[CONF_BATTERY] = item.entity_id
        elif item.domain == "binary_sensor" and kind == "battery":
            found.setdefault(CONF_BATTERY, item.entity_id)
        elif item.domain in ("select", "number") and (
            "sensitiv" in text or "empfindlich" in text
        ):
            found.setdefault(CONF_SENSITIVITY, item.entity_id)
    return found
