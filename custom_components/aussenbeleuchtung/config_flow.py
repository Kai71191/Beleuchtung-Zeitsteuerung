"""Einrichtung und spätere Änderung der Lichtkreise."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryFlow,
    OptionsFlow,
    SubentryFlowResult,
)
from homeassistant.const import CONF_NAME
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    EntitySelector,
    EntitySelectorConfig,
    TextSelector,
)

from .const import (
    CONF_BATTERY,
    CONF_BLOCKER,
    CONF_EXTRA_MOTION,
    CONF_LAMPS,
    CONF_LUX,
    CONF_MOTION,
    CONF_SENSITIVITY,
    CONF_SOC_ENTITY,
    DOMAIN,
    DOMAINS,
    GROUP_OUTDOOR,
    GROUP_SEASON,
    NAME,
    SUBENTRY_MOTION,
)
from .lookup import siblings
from .manager import LightingConfigEntry


def _pick(field: str, *, multiple: bool = False) -> EntitySelector:
    config = EntitySelectorConfig(domain=DOMAINS[field], multiple=multiple)
    if field == CONF_LAMPS:
        config["reorder"] = True
    return EntitySelector(config)


_LIGHTS = _pick(CONF_LAMPS, multiple=True)
SCHEMA = vol.Schema(
    {
        vol.Optional(GROUP_OUTDOOR, default=[]): _LIGHTS,
        vol.Optional(GROUP_SEASON, default=[]): _LIGHTS,
        vol.Optional(CONF_SOC_ENTITY): _pick(CONF_SOC_ENTITY),
    }
)
MOTION_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_NAME): TextSelector(),
        vol.Required(CONF_MOTION): _pick(CONF_MOTION),
        vol.Optional(CONF_EXTRA_MOTION): _pick(CONF_EXTRA_MOTION, multiple=True),
        vol.Required(CONF_LAMPS): _LIGHTS,
    }
)
SENSORS_SCHEMA = vol.Schema(
    {
        vol.Optional(CONF_LUX): _pick(CONF_LUX),
        vol.Optional(CONF_BATTERY): _pick(CONF_BATTERY),
        vol.Optional(CONF_SENSITIVITY): _pick(CONF_SENSITIVITY),
        vol.Optional(CONF_BLOCKER): _pick(CONF_BLOCKER),
    }
)


def _check(user_input: dict[str, Any], *, required: bool = True) -> dict[str, str]:
    outdoor, season = user_input[GROUP_OUTDOOR], user_input[GROUP_SEASON]
    if required and not outdoor and not season:
        return {"base": "no_lights"}
    if len({*outdoor, *season}) < len(outdoor) + len(season):
        return {"base": "duplicate"}
    return {}


class LightingConfigFlow(ConfigFlow, domain=DOMAIN):
    """Ersteinrichtung."""

    VERSION = 1

    @classmethod
    @callback
    def async_get_supported_subentry_types(
        cls, config_entry: LightingConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        """Bewegungsmelder lassen sich einzeln hinzufügen."""
        return {SUBENTRY_MOTION: MotionSubentryFlow}

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: LightingConfigEntry) -> LightingOptionsFlow:
        """Kreise später ergänzen oder entfernen."""
        return LightingOptionsFlow()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Lichtkreise auswählen."""
        errors: dict[str, str] = {}
        if user_input is not None and not (errors := _check(user_input)):
            return self.async_create_entry(
                title=NAME, data={}, options=user_input
            )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(SCHEMA, user_input),
            errors=errors,
        )


class LightingOptionsFlow(OptionsFlow):
    """Lichtkreise ergänzen, entfernen oder den Akku-Sensor ändern."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Auswahl anzeigen."""
        errors: dict[str, str] = {}
        if user_input is not None and not (errors := _check(user_input, required=False)):
            return self.async_create_entry(data=user_input)
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                SCHEMA, user_input or self.config_entry.options
            ),
            errors=errors,
        )


class MotionSubentryFlow(ConfigSubentryFlow):
    """Bewegungsmelder hinzufügen oder ändern."""

    def __init__(self) -> None:
        """Initialisieren."""
        self._basics: dict[str, Any] = {}

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Name, Melder und Lampen."""
        return await self._async_basics("user", user_input, {})

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Vorhandenen Melder ändern."""
        subentry = self._get_reconfigure_subentry()
        return await self._async_basics(
            "reconfigure", user_input, {CONF_NAME: subentry.title, **subentry.data}
        )

    async def _async_basics(
        self, step: str, user_input: dict[str, Any] | None, current: dict[str, Any]
    ) -> SubentryFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            if user_input[CONF_LAMPS]:
                self._basics = user_input
                return await self.async_step_sensors()
            errors["base"] = "no_lights"
        return self.async_show_form(
            step_id=step,
            data_schema=self.add_suggested_values_to_schema(
                MOTION_SCHEMA, user_input or current
            ),
            errors=errors,
        )

    async def async_step_sensors(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Weitere Werte des Melders, vom selben Gerät vorausgefüllt."""
        subentry = (
            self._get_reconfigure_subentry() if self.source != "user" else None
        )
        if user_input is None:
            same = subentry and subentry.data[CONF_MOTION] == self._basics[CONF_MOTION]
            found = siblings(self.hass, self._basics[CONF_MOTION])
            if subentry and (blocker := subentry.data.get(CONF_BLOCKER)):
                found[CONF_BLOCKER] = blocker
            return self.async_show_form(
                step_id="sensors",
                data_schema=self.add_suggested_values_to_schema(
                    SENSORS_SCHEMA,
                    subentry.data if same else found,
                ),
            )
        title = self._basics[CONF_NAME].strip() or self._basics[CONF_MOTION]
        main = self._basics[CONF_MOTION]
        extra = [
            eid for eid in self._basics.get(CONF_EXTRA_MOTION, []) if eid != main
        ]
        data = {
            CONF_MOTION: main,
            **({CONF_EXTRA_MOTION: extra} if extra else {}),
            CONF_LAMPS: self._basics[CONF_LAMPS],
            **user_input,
        }
        if subentry is None:
            return self.async_create_entry(title=title, data=data)
        return self.async_update_and_abort(
            self._get_entry(), subentry, title=title, data=data
        )
