"""Konstanten der Integration."""

from __future__ import annotations

from datetime import date
from typing import Any, Final

import voluptuous as vol

DOMAIN: Final = "aussenbeleuchtung"
SIGNAL_UPDATE: Final = f"{DOMAIN}_update"
VERSION: Final = "1.13.0"

# Sichtbarer Name. Die Kennung DOMAIN bleibt, an ihr hängen Einstellungen,
# Entitäten und Dashboard-Karten.
NAME: Final = "Beleuchtung Zeitsteuerung"
OLD_NAME: Final = "Außenbeleuchtung"

GROUP_OUTDOOR: Final = "aussen"
GROUP_SEASON: Final = "saison"
GROUPS: Final = (GROUP_OUTDOOR, GROUP_SEASON)
GROUP_NAMES: Final = {
    GROUP_OUTDOOR: "Lampen Zeit",
    GROUP_SEASON: "Saisonbeleuchtung",
}

CONF_SOC_ENTITY: Final = "soc_entity"

# Bewegungsmelder (je Melder ein Untereintrag)
SUBENTRY_MOTION: Final = "motion"
CONF_MOTION: Final = "motion"
CONF_EXTRA_MOTION: Final = "motion_extra"
CONF_LAMPS: Final = "lamps"
CONF_LUX: Final = "lux"
CONF_BATTERY: Final = "battery"
CONF_SENSITIVITY: Final = "sensitivity"
CONF_BLOCKER: Final = "blocker"
# Erlaubte Entitätsarten je Auswahlfeld
DOMAINS: Final = {
    CONF_LAMPS: ["light", "switch", "input_boolean", "group"],
    CONF_MOTION: ["binary_sensor", "input_boolean"],
    CONF_EXTRA_MOTION: ["binary_sensor", "input_boolean"],
    CONF_SOC_ENTITY: ["sensor", "input_number"],
    CONF_LUX: ["sensor", "input_number"],
    CONF_BATTERY: ["sensor", "binary_sensor", "input_number"],
    CONF_SENSITIVITY: ["select", "number", "input_select", "input_number", "sensor"],
    CONF_BLOCKER: [
        "input_boolean",
        "binary_sensor",
        "switch",
        "schedule",
        "calendar",
        "media_player",
        "person",
    ],
}
DAY_SLOTS: Final = ("early", "noon", "evening", "night")

# Betriebsart eines Bereichs
MODE_AUTO: Final = "auto"
MODE_OFF: Final = "off"
GROUP_MODES: Final = [MODE_AUTO, MODE_OFF]

# Betriebsart eines einzelnen Kreises
CIRCUIT_SHARED: Final = "shared"
CIRCUIT_OWN: Final = "own"
CIRCUIT_OFF: Final = "off"
CIRCUIT_MODES: Final = [CIRCUIT_SHARED, CIRCUIT_OWN, CIRCUIT_OFF]

MORNING: Final = "morning"
EVENING: Final = "evening"
SLOTS: Final = (MORNING, EVENING)

TYPE_TIME: Final = "time"
TYPE_SUNRISE: Final = "sunrise"
TYPE_SUNSET: Final = "sunset"

MAX_OFFSET: Final = 720

TIME = vol.All(str, vol.Match(r"^([01]\d|2[0-3]):[0-5]\d$"))
POINT_SCHEMA = vol.Schema(
    {
        vol.Required("type"): vol.In([TYPE_TIME, TYPE_SUNRISE, TYPE_SUNSET]),
        vol.Required("time"): TIME,
        vol.Required("offset"): vol.All(
            vol.Coerce(int), vol.Range(min=-MAX_OFFSET, max=MAX_OFFSET)
        ),
    }
)
SLOT_SCHEMA = vol.Schema(
    {
        vol.Required("enabled"): bool,
        vol.Required("on"): POINT_SCHEMA,
        vol.Required("off"): POINT_SCHEMA,
    }
)
SCHEDULE_SCHEMA = vol.Schema(
    {
        vol.Required(MORNING): SLOT_SCHEMA,
        vol.Required(EVENING): SLOT_SCHEMA,
        # Andere Zeiten an bestimmten Wochentagen (0 = Montag)
        vol.Optional("alt"): {
            vol.Required("enabled"): bool,
            vol.Required("days"): vol.All(
                [vol.All(int, vol.Range(min=0, max=6))], vol.Unique()
            ),
            vol.Required(MORNING): SLOT_SCHEMA,
            vol.Required(EVENING): SLOT_SCHEMA,
        },
    }
)

# Licht beim Einschalten; None heißt "wie zuletzt"
_COLOR_PART = vol.All(vol.Coerce(int), vol.Range(min=0, max=255))
LIGHT_SCHEMA = vol.Schema(
    {
        vol.Required("brightness"): vol.Any(
            None, vol.All(vol.Coerce(int), vol.Range(min=1, max=100))
        ),
        vol.Required("color"): vol.Any(
            None,
            {
                vol.Required("type"): "temp",
                vol.Required("kelvin"): vol.All(
                    vol.Coerce(int), vol.Range(min=1000, max=12000)
                ),
            },
            {
                vol.Required("type"): "rgb",
                vol.Required("rgb"): vol.All(
                    [_COLOR_PART], vol.Length(min=3, max=3)
                ),
            },
        ),
    }
)


def _month_day(value: str) -> str:
    """Tag im Jahr als MM-TT; der 29. Februar ist erlaubt."""
    try:
        month, day = (int(part) for part in value.split("-"))
        return date(2000, month, day).strftime("%m-%d")
    except (AttributeError, ValueError) as err:
        raise vol.Invalid("Datum muss MM-TT sein") from err


SEASON_SCHEMA = vol.Schema(
    {
        vol.Required("enabled"): bool,
        vol.Required("start"): _month_day,
        vol.Required("end"): _month_day,
    }
)
_SECONDS = vol.All(vol.Coerce(int), vol.Range(min=0, max=300))
FADE_SCHEMA = vol.Schema(
    {
        vol.Required("enabled"): bool,
        vol.Required("on"): _SECONDS,
        vol.Required("off"): _SECONDS,
    }
)

STARTS_SCHEMA = vol.Schema({vol.Required(slot): TIME for slot in DAY_SLOTS})
DAY_SLOTS_SCHEMA = vol.Schema(
    {
        vol.Required(slot): {
            vol.Required("enabled"): bool,
            # Leuchtdauer in Minuten ab erkannter Bewegung
            vol.Required("delay"): vol.All(
                vol.Coerce(int), vol.Range(min=0, max=120)
            ),
            vol.Required("light"): LIGHT_SCHEMA,
        }
        for slot in DAY_SLOTS
    }
)


def default_motion() -> dict[str, Any]:
    """Startwerte, die für alle Bewegungsmelder gelten."""
    return {
        "mode": MODE_AUTO,
        "starts": {
            "early": "06:00",
            "noon": "11:00",
            "evening": "17:00",
            "night": "22:00",
        },
        "fade": {"enabled": False, "on": 1, "off": 5},
        # Dauerlicht endet nach so vielen Stunden, 0 = nie
        "permanent_hours": 3,
    }


def default_zone() -> dict[str, Any]:
    """Startwerte eines Bewegungsmelders."""
    lights = {
        "early": (70, 3000),
        "noon": (100, 4000),
        "evening": (60, 2700),
        "night": (20, 2200),
    }
    return {
        "enabled": True,
        "lux_enabled": True,
        "lux_max": 40,
        "adjust": False,
        "starts": None,
        # Sperre gilt, wenn die gewählte Entität an ("on") oder aus ("off") ist
        "block_when": "on",
        # Dauerlicht: Lampen bleiben an, Bewegung wird ignoriert
        "permanent": False,
        "permanent_since": None,
        "slots": {
            slot: {
                "enabled": True,
                "delay": 3,
                "light": {
                    "brightness": brightness,
                    "color": {"type": "temp", "kelvin": kelvin},
                },
            }
            for slot, (brightness, kelvin) in lights.items()
        },
    }


def default_schedule() -> dict[str, Any]:
    """Startwerte: abends wie bisher (Sonnenuntergang + 2 h), morgens bis Aufgang."""
    return {
        MORNING: {
            "enabled": True,
            "on": {"type": TYPE_TIME, "time": "06:00", "offset": 0},
            "off": {"type": TYPE_SUNRISE, "time": "08:00", "offset": 0},
        },
        EVENING: {
            "enabled": True,
            "on": {"type": TYPE_SUNSET, "time": "17:00", "offset": 0},
            "off": {"type": TYPE_SUNSET, "time": "22:00", "offset": 120},
        },
    }


def default_group(group: str) -> dict[str, Any]:
    """Startwerte eines Bereichs."""
    config = {
        "mode": MODE_AUTO,
        "soc_enabled": group == GROUP_OUTDOOR,
        "soc_min": 30,
        "schedule": default_schedule(),
        "fade": {"enabled": False, "on": 3, "off": 5},
    }
    if group == GROUP_SEASON:
        config["season"] = {"enabled": False, "start": "11-01", "end": "01-31"}
    return config


def default_circuit() -> dict[str, Any]:
    """Startwerte eines Lichtkreises."""
    return {
        "mode": CIRCUIT_SHARED,
        "name": None,
        "schedule": None,
        "light": {"brightness": None, "color": None},
    }
