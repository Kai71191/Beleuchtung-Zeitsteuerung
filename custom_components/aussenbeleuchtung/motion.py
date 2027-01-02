"""Bewegungsmelder: Licht bei Bewegung, abhängig von Helligkeit und Tageszeit.

Zusammenspiel mit dem Zeitplan: Eine Lampe, die der Melder eingeschaltet hat,
ist "gehalten". Die Leuchtdauer des Zeitfensters läuft ab der erkannten
Bewegung; jede neue Erkennung startet sie neu. Ist sie abgelaufen und wird noch
Bewegung gemeldet, bleibt das Licht an, bis die Bewegung endet. Lampen, die schon
leuchteten, werden nur auf Wunsch angepasst und danach zurückgestellt.
Übernimmt der Zeitplan oder jemand von Hand, endet das Halten.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Iterable
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.components.light import (
    ATTR_BRIGHTNESS,
    ATTR_COLOR_MODE,
    ATTR_COLOR_TEMP_KELVIN,
    ATTR_RGB_COLOR,
    ColorMode,
)
from homeassistant.const import STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import Event, State, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_call_later, async_track_state_change_event
from homeassistant.util import dt as dt_util

from .const import (
    CONF_BATTERY,
    CONF_BLOCKER,
    CONF_EXTRA_MOTION,
    CONF_LAMPS,
    CONF_LUX,
    CONF_MOTION,
    CONF_SENSITIVITY,
    DAY_SLOTS,
    MODE_AUTO,
    SUBENTRY_MOTION,
    default_motion,
    default_zone,
)

if TYPE_CHECKING:
    from .manager import LightingManager

_LOGGER = logging.getLogger(__name__)

# So lange darf ein Lux-Wert aus der Zeit mit eigenem Licht ignoriert werden
STALE_LUX = timedelta(minutes=30)

# Zustände, die bei einer Sperre als "an" zählen
BLOCK_ACTIVE = {STATE_ON, "playing", "home"}


@dataclass(slots=True)
class Zone:
    """Ein Bewegungsmelder mit seinen Lampen."""

    id: str
    name: str
    motions: list[str]
    lamps: list[str]
    lux: str | None
    battery: str | None
    sensitivity: str | None
    blocker: str | None
    settings: dict[str, Any] = field(default_factory=dict)
    # Laufzeit: aktiv heißt Leuchtdauer läuft oder Bewegung hält an
    active: bool = False
    slot: str | None = None
    until: datetime | None = None
    lit_until: datetime | None = None
    # Letzte erkannte Bewegung (ISO, UTC), übersteht Neustarts
    last_motion: str | None = None
    cancel: Callable[[], None] | None = None
    cancel_permanent: Callable[[], None] | None = None


def ordered_starts(starts: dict[str, str]) -> list[tuple[time, str]]:
    """Tageszeiten nach Beginn sortiert."""
    return sorted(
        ((time.fromisoformat(starts[slot]), slot) for slot in DAY_SLOTS),
        key=lambda item: item[0],
    )


def slot_at(starts: dict[str, str], moment: time) -> str:
    """Tageszeit zu einer Uhrzeit. Vor dem ersten Beginn gilt die letzte."""
    order = ordered_starts(starts)
    return next((slot for begin, slot in reversed(order) if begin <= moment), order[-1][1])


def capture(state: State) -> dict[str, Any]:
    """Aktuelles Licht so festhalten, dass es sich wiederherstellen lässt."""
    attrs = state.attributes
    data: dict[str, Any] = {}
    if attrs.get(ATTR_BRIGHTNESS) is not None:
        data[ATTR_BRIGHTNESS] = attrs[ATTR_BRIGHTNESS]
    if attrs.get(ATTR_COLOR_MODE) == ColorMode.COLOR_TEMP:
        if attrs.get(ATTR_COLOR_TEMP_KELVIN):
            data[ATTR_COLOR_TEMP_KELVIN] = attrs[ATTR_COLOR_TEMP_KELVIN]
    elif attrs.get(ATTR_COLOR_MODE) not in (
        None,
        ColorMode.BRIGHTNESS,
        ColorMode.ONOFF,
        ColorMode.WHITE,
    ) and attrs.get(ATTR_RGB_COLOR):
        data[ATTR_RGB_COLOR] = list(attrs[ATTR_RGB_COLOR])
    return data


class MotionController:
    """Wertet alle Bewegungsmelder aus."""

    def __init__(self, manager: LightingManager) -> None:
        """Melder aus den Untereinträgen übernehmen."""
        self.manager = manager
        self.hass = manager.hass
        self.config: dict[str, Any] = default_motion()
        self.zones: dict[str, Zone] = {
            sub.subentry_id: Zone(
                id=sub.subentry_id,
                name=sub.title,
                motions=[sub.data[CONF_MOTION], *sub.data.get(CONF_EXTRA_MOTION, [])],
                lamps=list(sub.data[CONF_LAMPS]),
                lux=sub.data.get(CONF_LUX),
                battery=sub.data.get(CONF_BATTERY),
                sensitivity=sub.data.get(CONF_SENSITIVITY),
                blocker=sub.data.get(CONF_BLOCKER),
            )
            for sub in manager.entry.subentries.values()
            if sub.subentry_type == SUBENTRY_MOTION
        }
        # Je Lampe: {"prev": None (war aus) oder Licht davor, "zones": [ids]}
        self.held: dict[str, dict[str, Any]] = {}
        self._stored_zones: dict[str, Any] = {}
        self._unsub: list[Callable[[], None]] = []
        self._started = False

    # ---------------------------------------------------------------- Aufbau

    def load(self, data: dict[str, Any]) -> None:
        """Gespeicherte Einstellungen übernehmen."""
        self.config = default_motion() | data.get("config", {})
        self._stored_zones = data.get("zones", {})
        for zone in self.zones.values():
            stored = dict(self._stored_zones.get(zone.id, {}))
            # Bis 1.3.0 gab es eine Zeit je Melder, jetzt je Zeitfenster.
            delay = stored.pop("delay", 3)
            for slot in stored.get("slots", {}).values():
                slot.setdefault("delay", delay)
            zone.settings = default_zone() | stored
            zone.last_motion = data.get("last_motion", {}).get(zone.id)
        self.held = data.get("held", {})

    def data(self) -> dict[str, Any]:
        """Zu speichernder Stand."""
        return {
            "config": self.config,
            "zones": {zone.id: zone.settings for zone in self.zones.values()},
            "held": self.held,
            "last_motion": {
                zone.id: zone.last_motion
                for zone in self.zones.values()
                if zone.last_motion
            },
        }

    async def async_start(self) -> None:
        """Überwachung beginnen und angefangene Schaltungen fortsetzen."""
        self._started = True
        if sensors := {eid for zone in self.zones.values() for eid in zone.motions}:
            self._unsub.append(
                async_track_state_change_event(self.hass, sensors, self._motion_changed)
            )
        if sensors := {zone.lux for zone in self.zones.values() if zone.lux}:
            self._unsub.append(
                async_track_state_change_event(self.hass, sensors, self._lux_changed)
            )
        if blockers := {zone.blocker for zone in self.zones.values() if zone.blocker}:
            self._unsub.append(
                async_track_state_change_event(
                    self.hass, blockers, self._blocker_changed
                )
            )
        orphans = []
        for eid, hold in list(self.held.items()):
            hold["zones"] = [
                zid
                for zid in hold["zones"]
                if zid in self.zones
                and (
                    eid in self.zones[zid].lamps
                    or eid in self.lamps_of(self.zones[zid])
                )
            ]
            for zid in hold["zones"]:
                self.zones[zid].active = True
            if not hold["zones"]:
                orphans.append((eid, self.held.pop(eid)["prev"]))
        jobs = [self._give_back(eid, prev) for eid, prev in orphans]
        for zone in self.zones.values():
            if zone.settings["permanent"] and self._usable(zone):
                zone.active = True
                if not zone.settings["permanent_since"]:
                    # Vor Version 1.9.0 eingeschaltet: Zeit läuft ab jetzt
                    zone.settings["permanent_since"] = dt_util.utcnow().isoformat()
                self._arm_permanent(zone)
            elif not zone.active:
                if self._moving(zone):
                    jobs += self._begin(zone)
            elif not self._usable(zone):
                jobs += self._end(zone)
            elif not self._moving(zone):
                self._arm(zone, self.slot_of(zone))
                if zone.until is None:
                    jobs += self._end(zone)
        await self._run(jobs)

    def stop(self) -> None:
        """Überwachung beenden. Gehaltene Lampen bleiben gespeichert."""
        self._started = False
        for unsub in self._unsub:
            unsub()
        self._unsub.clear()
        for zone in self.zones.values():
            self._cancel(zone)
            if zone.cancel_permanent:
                zone.cancel_permanent()
                zone.cancel_permanent = None

    # ------------------------------------------------------------- Bewertung

    def _moving(self, zone: Zone) -> bool:
        """Ob mindestens einer der Melder Bewegung meldet."""
        return any(
            (state := self.hass.states.get(eid)) is not None
            and state.state == STATE_ON
            for eid in zone.motions
        )

    def _blocked(self, zone: Zone) -> bool:
        """Ob die Sperre aktiv ist. Ohne bekannten Zustand sperrt sie nicht."""
        if not zone.blocker or not (state := self.hass.states.get(zone.blocker)):
            return False
        if state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return False
        active = state.state in BLOCK_ACTIVE
        return active == (zone.settings["block_when"] == "on")

    def _usable(self, zone: Zone) -> bool:
        return self.config["mode"] == MODE_AUTO and zone.settings["enabled"]

    def _dark(self, zone: Zone) -> bool:
        """Dunkel genug? Ohne Messwert gilt es als dunkel."""
        if not zone.lux or not zone.settings["lux_enabled"]:
            return True
        lux = self.manager.number_of(zone.lux)
        state = self.hass.states.get(zone.lux)
        if (
            state
            and zone.lit_until
            and state.last_reported < zone.lit_until
            and dt_util.utcnow() - zone.lit_until < STALE_LUX
        ):
            # Der Wert stammt noch aus der Zeit, als die eigene Lampe leuchtete.
            return True
        return lux is None or lux < zone.settings["lux_max"]

    def lamps_of(self, zone: Zone) -> list[str]:
        """Einzelne Lampen des Melders, Gruppen aufgelöst."""
        lamps = [lamp for eid in zone.lamps for lamp in self.manager.expand(eid)]
        return list(dict.fromkeys(lamps))

    def holds(self, eid: str) -> bool:
        """Ob ein Melder die Lampe oder einen Teil der Gruppe gerade hält."""
        return any(lamp in self.held for lamp in (eid, *self.manager.expand(eid)))

    def is_permanent(self, eid: str) -> bool:
        """Ob für die Lampe Dauerlicht gilt."""
        return any(
            zone.settings["permanent"] and eid in self.lamps_of(zone)
            for zone in self.zones.values()
        )

    def starts_of(self, zone: Zone) -> dict[str, str]:
        """Eigene oder gemeinsame Zeitfenster."""
        return zone.settings["starts"] or self.config["starts"]

    def slot_of(self, zone: Zone) -> str:
        """Aktuelle Tageszeit."""
        return slot_at(self.starts_of(zone), dt_util.now().time())

    # ------------------------------------------------------------ Ereignisse

    @callback
    def _motion_changed(self, event: Event) -> None:
        old, new = event.data["old_state"], event.data["new_state"]
        was = old is not None and old.state == STATE_ON
        now = new is not None and new.state == STATE_ON
        if was == now:
            return
        jobs: list[Any] = []
        for zone in self.zones.values():
            if event.data["entity_id"] not in zone.motions:
                continue
            if now:
                # Auch merken, wenn es zu hell oder der Melder abgeschaltet ist
                zone.last_motion = dt_util.utcnow().isoformat()
                jobs += self._begin(zone)
            elif (
                zone.active
                and zone.until is None
                and not zone.settings["permanent"]
                and not self._moving(zone)
            ):
                # Leuchtdauer ist schon abgelaufen, nur die Bewegung hielt noch
                jobs += self._end(zone)
        self._schedule(jobs)

    @callback
    def _lux_changed(self, event: Event) -> None:
        """Wird es während einer Bewegung dunkel, geht das Licht noch an."""
        self._try_again(event.data["entity_id"], "lux")

    @callback
    def _blocker_changed(self, event: Event) -> None:
        """Endet die Sperre während einer Bewegung, geht das Licht noch an."""
        self._try_again(event.data["entity_id"], "blocker")
        self.manager.notify()

    @callback
    def _try_again(self, eid: str, source: str) -> None:
        jobs: list[Any] = []
        for zone in self.zones.values():
            if (
                getattr(zone, source) == eid
                and not zone.active
                and self._moving(zone)
            ):
                jobs += self._begin(zone)
        if jobs:
            self._schedule(jobs)

    @callback
    def _schedule(self, jobs: list[Any]) -> None:
        self.manager.entry.async_create_task(self.hass, self._run(jobs))

    async def _run(self, jobs: Iterable[Any]) -> None:
        await asyncio.gather(*jobs)
        self.manager.save()
        self.manager.notify()

    # ---------------------------------------------------------------- Ablauf
    # Diese Methoden ändern den Zustand sofort und liefern die Schaltbefehle.

    def _begin(self, zone: Zone) -> list[Any]:
        """Bewegung beginnt."""
        if zone.settings["permanent"]:
            return []
        if not self._usable(zone) or self._blocked(zone):
            return []
        if zone.active:
            self._cancel(zone)
        elif not self._dark(zone):
            return []
        slot = self.slot_of(zone)
        if not zone.settings["slots"][slot]["enabled"]:
            return []
        new_slot, zone.slot, zone.active = zone.slot != slot, slot, True
        self._arm(zone, slot)
        todo = []
        for eid in self.lamps_of(zone):
            state = self.hass.states.get(eid)
            if state is None or state.state == STATE_UNAVAILABLE:
                continue
            if self.is_permanent(eid):
                # Dauerlicht eines anderen Melders hat Vorrang
                continue
            hold = self.held.get(eid)
            if not self.manager.is_lit(eid):
                self._hold(eid, zone, self._before(eid, state))
            elif hold:
                known = zone.id in hold["zones"]
                self._hold(eid, zone, hold["prev"])
                if known and not new_slot:
                    continue
            elif zone.settings["adjust"]:
                self._hold(eid, zone, self._before(eid, state))
            else:
                continue
            todo.append(eid)
        return self._light_jobs(zone, todo)

    def _set_permanent(self, zone: Zone, on: bool) -> list[Any]:
        """Dauerlicht mit dem Licht der aktuellen Tageszeit ein- oder ausschalten."""
        if zone.settings["permanent"] == on:
            return []
        if not on:
            zone.settings["permanent"] = False
            self._arm_permanent(zone)
            slot = self.slot_of(zone)
            if (
                self._moving(zone)
                and self._usable(zone)
                and not self._blocked(zone)
                and zone.settings["slots"][slot]["enabled"]
            ):
                # Es ist noch jemand da: ohne Flackern normal weiterlaufen
                self._arm(zone, slot)
                return []
            return self._end(zone)
        if not self._usable(zone):
            raise HomeAssistantError(f"„{zone.name}“ ist ausgeschaltet")
        zone.settings["permanent"] = True
        zone.settings["permanent_since"] = dt_util.utcnow().isoformat()
        self._arm_permanent(zone)
        self._cancel(zone)
        zone.slot, zone.active = self.slot_of(zone), True
        todo = []
        for eid in self.lamps_of(zone):
            state = self.hass.states.get(eid)
            if state is None or state.state == STATE_UNAVAILABLE:
                continue
            hold = self.held.get(eid)
            if hold and self.manager.is_lit(eid):
                self._hold(eid, zone, hold["prev"])
            else:
                self._hold(eid, zone, self._before(eid, state))
            todo.append(eid)
        return self._light_jobs(zone, todo)

    def _permanent_until(self, zone: Zone) -> datetime | None:
        """Wann das Dauerlicht von selbst endet."""
        hours, since = self.config["permanent_hours"], zone.settings["permanent_since"]
        if not zone.settings["permanent"] or not hours or not since:
            return None
        return datetime.fromisoformat(since) + timedelta(hours=hours)

    def _arm_permanent(self, zone: Zone) -> None:
        """Ende des Dauerlichts vormerken; Vergangenes endet sofort."""
        if zone.cancel_permanent:
            zone.cancel_permanent()
            zone.cancel_permanent = None
        if not (until := self._permanent_until(zone)):
            return

        @callback
        def finished(_now: datetime) -> None:
            zone.cancel_permanent = None
            self._schedule(self._set_permanent(zone, False))

        left = max((until - dt_util.utcnow()).total_seconds(), 0)
        zone.cancel_permanent = async_call_later(self.hass, left, finished)

    def _arm(self, zone: Zone, slot: str) -> None:
        """Leuchtdauer des Zeitfensters starten."""
        self._cancel(zone)
        # 0 Minuten: Dann entscheidet allein das Ende der Bewegung.
        delay = timedelta(minutes=zone.settings["slots"][slot]["delay"])

        @callback
        def finished(_now: datetime) -> None:
            zone.cancel = None
            zone.until = None
            # Wird noch Bewegung gemeldet, endet das Licht erst mit ihr.
            keep = self._moving(zone) and not self._blocked(zone)
            self._schedule([] if keep else self._end(zone))

        if not delay:
            return
        zone.until = dt_util.utcnow() + delay
        zone.cancel = async_call_later(self.hass, delay, finished)

    def _end(self, zone: Zone) -> list[Any]:
        """Leuchtdauer vorbei: Lampen zurückgeben."""
        self._cancel(zone)
        zone.active, zone.slot = False, None
        jobs, off = [], []
        for eid, hold in list(self.held.items()):
            if zone.id not in hold["zones"]:
                continue
            hold["zones"].remove(zone.id)
            zone.lit_until = dt_util.utcnow()
            if not hold["zones"]:
                del self.held[eid]
                prev = hold["prev"]
                if prev is None and not self.manager.off_by_hand(eid):
                    # Was der Zeitplan an haben will, schaltet kein Melder aus.
                    prev = self.manager.scheduled(eid)
                if prev is None:
                    off.append(eid)
                else:
                    jobs.append(self._give_back(eid, prev))
        return jobs + [self._give_back(e, None) for e in self._bundle(zone, off)]

    def _before(self, eid: str, state: State) -> dict[str, Any] | None:
        """Wohin die Lampe nach der Bewegung zurückkehrt. None heißt aus."""
        scheduled = self.manager.scheduled(eid)
        if self.manager.is_lit(eid):
            # Mitten im Dimmen wäre die momentane Helligkeit falsch.
            if scheduled and self.manager.is_changing(eid):
                return scheduled
            return capture(state)
        if scheduled is not None and not self.manager.off_by_hand(eid):
            return scheduled
        return None

    def _bundle(self, zone: Zone, lamps: list[str]) -> list[str]:
        """Ganze Gruppen mit einem Befehl schalten, sonst einzelne Lampen."""
        rest, targets = set(lamps), []
        for eid in zone.lamps:
            members = self.manager.expand(eid)
            if len(members) > 1 and rest.issuperset(members):
                targets.append(eid)
                rest.difference_update(members)
        return targets + [lamp for lamp in lamps if lamp in rest]

    def _light_jobs(
        self, zone: Zone, lamps: list[str], *, soft: bool = True
    ) -> list[Any]:
        return [
            self._light_up(eid, zone, soft=soft) for eid in self._bundle(zone, lamps)
        ]

    @staticmethod
    def _cancel(zone: Zone) -> None:
        zone.until = None
        if zone.cancel:
            zone.cancel()
            zone.cancel = None

    def _hold(self, eid: str, zone: Zone, prev: dict[str, Any] | None) -> None:
        zones = [z for z in self.held.get(eid, {}).get("zones", []) if z != zone.id]
        self.held[eid] = {"prev": prev, "zones": [*zones, zone.id]}

    async def _light_up(self, eid: str, zone: Zone, *, soft: bool = True) -> None:
        light = zone.settings["slots"][zone.slot or self.slot_of(zone)]["light"]
        await self._send(eid, True, self.manager.light_data(eid, light), soft=soft)

    async def _give_back(self, eid: str, prev: dict[str, Any] | None) -> None:
        """Vorherigen Zustand herstellen: aus oder das Licht davor."""
        if prev is None:
            await self._send(eid, False, {})
            return
        # Wer die Lampe inzwischen ausgeschaltet hat, will sie nicht wieder an.
        state = self.hass.states.get(eid)
        if prev and state is not None and state.state == STATE_ON:
            await self._send(eid, True, prev)

    async def _send(
        self, eid: str, turn_on: bool, data: dict[str, Any], *, soft: bool = True
    ) -> None:
        try:
            await self.manager.call(
                eid, turn_on, data, self.config["fade"] if soft else None
            )
        except Exception as err:  # noqa: BLE001 - eine Lampe darf andere nicht stoppen
            _LOGGER.warning("%s bei Bewegung nicht geschaltet: %s", eid, err)

    # ------------------------------------------- Zusammenspiel mit Zeitplan

    def release(self, eid: str) -> None:
        """Jemand anderes bestimmt jetzt über die Lampe."""
        self.held.pop(eid, None)

    def schedule_on(self, eid: str, light: dict[str, Any]) -> list[str]:
        """Zeitplan schaltet einen Kreis ein. Liefert, was jetzt zu schalten ist.

        Lampen mit Dauerlicht oder angepasstem Licht folgen nach der Bewegung.
        """
        lamps = self.manager.expand(eid)
        waiting = set()
        for lamp in {eid, *lamps}:
            zones = [
                self.zones[z]
                for z in self.held.get(lamp, {}).get("zones", [])
                if z in self.zones
            ]
            if any(z.settings["adjust"] or z.settings["permanent"] for z in zones):
                self.held[lamp]["prev"] = self.manager.light_data(lamp, light)
                waiting.add(lamp)
            else:
                self.release(lamp)
        if eid in waiting or waiting.issuperset(lamps):
            return []
        return [lamp for lamp in lamps if lamp not in waiting] if waiting else [eid]

    async def schedule_off(self, eid: str) -> list[str]:
        """Zeitplan schaltet einen Kreis aus. Liefert, was jetzt zu schalten ist.

        Wo noch Bewegung ist, bleibt das Licht an und gehört dann dem Melder.
        """
        lamps = self.manager.expand(eid)
        kept = set()
        for lamp in lamps:
            if hold := self.held.get(lamp):
                hold["prev"] = None
                kept.add(lamp)
                continue
            for zone in self.zones.values():
                if zone.active and lamp in self.lamps_of(zone):
                    self._hold(lamp, zone, None)
                    await self._light_up(lamp, zone)
                    kept.add(lamp)
                    break
        return [lamp for lamp in lamps if lamp not in kept] if kept else [eid]

    # ---------------------------------------------------------- Einstellungen

    async def async_update(self, changes: dict[str, Any]) -> None:
        """Betriebsart oder gemeinsame Zeitfenster ändern."""
        self.config.update(deepcopy(changes))
        if "permanent_hours" in changes:
            for zone in self.zones.values():
                self._arm_permanent(zone)
        await self._refresh(self.zones.values(), relight=False)

    async def async_update_zone(self, zone_id: str, changes: dict[str, Any]) -> None:
        """Einstellungen eines Melders ändern."""
        zone = self.zones[zone_id]
        changes = deepcopy(changes)
        permanent = changes.pop("permanent", None)
        zone.settings.update(changes)
        await self._refresh([zone], relight="slots" in changes)
        if permanent is not None:
            await self._run(self._set_permanent(zone, permanent))

    async def _refresh(self, zones: Iterable[Zone], *, relight: bool) -> None:
        jobs: list[Any] = []
        for zone in zones:
            if not self._usable(zone):
                # Ausschalten beendet auch das Dauerlicht
                zone.settings["permanent"] = False
                self._arm_permanent(zone)
                if zone.active:
                    jobs += self._end(zone)
            elif zone.active and relight:
                # Leuchtet es gerade, ist die neue Einstellung sofort zu sehen.
                lit = [
                    eid
                    for eid, hold in self.held.items()
                    if zone.id in hold["zones"]
                    and (state := self.hass.states.get(eid))
                    and state.state == STATE_ON
                ]
                jobs += self._light_jobs(zone, lit, soft=False)
            elif not zone.active and self._started and self._moving(zone):
                jobs += self._begin(zone)
        await self._run(jobs)

    # ---------------------------------------------------------------- Ausgabe

    def _windows(self, starts: dict[str, str]) -> list[dict[str, str]]:
        order = ordered_starts(starts)
        return [
            {
                "slot": slot,
                "start": begin.strftime("%H:%M"),
                "end": order[(i + 1) % len(order)][0].strftime("%H:%M"),
            }
            for i, (begin, slot) in enumerate(order)
        ]

    def snapshot(self) -> dict[str, Any]:
        """Stand für die Oberfläche."""
        return {
            "id": "motion",
            **self.config,
            "windows": self._windows(self.config["starts"]),
            "zones": [
                {
                    "id": zone.id,
                    "name": zone.name,
                    "motions": zone.motions,
                    "blocker": zone.blocker,
                    "blocked": self._blocked(zone),
                    "lamps": zone.lamps,
                    "lux": zone.lux,
                    "battery": zone.battery,
                    "sensitivity": zone.sensitivity,
                    **zone.settings,
                    "active": zone.active,
                    "permanent_until": until.isoformat()
                    if (until := self._permanent_until(zone))
                    else None,
                    "last_motion": zone.last_motion,
                    "lit": any(zone.id in h["zones"] for h in self.held.values()),
                    "until": zone.until.isoformat() if zone.until else None,
                    "windows": self._windows(self.starts_of(zone)),
                }
                for zone in self.zones.values()
            ],
        }
