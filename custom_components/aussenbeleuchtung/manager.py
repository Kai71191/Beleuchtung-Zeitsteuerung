"""Herzstück: hält die Einstellungen und schaltet die Lichtkreise.

Geschaltet wird nur, wenn sich der Soll-Zustand eines Kreises ändert. Wer
zwischendurch von Hand schaltet, wird also bis zum nächsten Schaltpunkt nicht
überstimmt. Der zuletzt geschaltete Soll-Zustand wird gespeichert; nach einem
Neustart wird ein verpasster Schaltpunkt deshalb nachgeholt.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Coroutine, Iterable, Mapping
from copy import deepcopy
from datetime import date, datetime, timedelta
from functools import partial
import json
import logging
import math
from typing import Any

from homeassistant.components.light import (
    ATTR_BRIGHTNESS,
    ATTR_BRIGHTNESS_PCT,
    ATTR_COLOR_TEMP_KELVIN,
    ATTR_MAX_COLOR_TEMP_KELVIN,
    ATTR_MIN_COLOR_TEMP_KELVIN,
    ATTR_RGB_COLOR,
    ATTR_SUPPORTED_COLOR_MODES,
    ATTR_TRANSITION,
    ColorMode,
    LightEntityFeature,
    brightness_supported,
    color_supported,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    ATTR_ENTITY_ID,
    ATTR_GROUP_ENTITIES,
    ATTR_SUPPORTED_FEATURES,
    EVENT_CORE_CONFIG_UPDATE,
    SERVICE_TURN_OFF,
    SERVICE_TURN_ON,
    STATE_ON,
    STATE_UNAVAILABLE,
)
from homeassistant.core import Event, HomeAssistant, callback, split_entity_id
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import (
    async_call_later,
    async_track_entity_registry_updated_event,
    async_track_point_in_utc_time,
    async_track_state_change_event,
)
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store
from homeassistant.helpers.sun import get_astral_event_date
from homeassistant.util import dt as dt_util

from .const import (
    CIRCUIT_OFF,
    CIRCUIT_OWN,
    CONF_LAMPS,
    CONF_SOC_ENTITY,
    DOMAIN,
    DOMAINS,
    GROUP_NAMES,
    GROUPS,
    MODE_AUTO,
    MODE_OFF,
    MORNING,
    SIGNAL_UPDATE,
    SLOTS,
    default_circuit,
    default_group,
)
from .motion import MotionController
from .schedule import (
    Window,
    build_windows,
    in_season,
    is_on,
    next_change,
    resolve_slot,
    uses_alt,
)

_LOGGER = logging.getLogger(__name__)

_BRIGHTNESS_KEYS = {ATTR_BRIGHTNESS, ATTR_BRIGHTNESS_PCT}
# Einstellungen werden gleich gesichert, Laufzeitdaten (letzte Bewegung,
# Schaltzustände) höchstens alle 5 Minuten und beim Beenden von HA.
# Nach dem Schalten wird geprüft, ob die Lampe wirklich gefolgt ist. Manche
# dimmen beim weichen Ausschalten nur auf 1 % und bleiben an.
CHECK_DELAYS = (2, 10, 30)
DIM_LEVEL = 8  # von 255, etwa 3 %
SAVE_DELAY = 2
STATE_SAVE_DELAY = 300
RETRY_DELAY = 60

type LightingConfigEntry = ConfigEntry[LightingManager]


class LightingManager:
    """Verwaltet Außen- und Saisonbeleuchtung."""

    def __init__(self, hass: HomeAssistant, entry: LightingConfigEntry) -> None:
        """Initialisieren."""
        self.hass = hass
        self.entry = entry
        self.soc_entity: str | None = entry.options.get(CONF_SOC_ENTITY) or None
        self.members: dict[str, list[str]] = {
            group: list(entry.options.get(group, [])) for group in GROUPS
        }
        self.groups: dict[str, dict[str, Any]] = {}
        self.circuits: dict[str, dict[str, Any]] = {}
        # Zuletzt geschalteter Soll-Zustand je Kreis
        self._applied: dict[str, bool] = {}
        # Akku-Entscheidung je Kreis: {"day": ISO-Datum, "blocked": bool}
        self._soc: dict[str, dict[str, Any]] = {}
        self._pending: set[str] = set()
        self._force_off: set[str] = set()
        self._store: Store[dict[str, Any]] = Store(hass, 1, DOMAIN)
        self._lock = asyncio.Lock()
        # Inhalt der Datei als (Einstellungen, Laufzeitdaten)
        self._saved: tuple[str, str] = ("", "")
        self._save_pending = False
        self._lamp_locks: dict[str, asyncio.Lock] = {}
        # Von uns ausgeschaltet: wann und mit welcher Helligkeit davor
        self._off_sent: dict[str, tuple[datetime, int | None]] = {}
        self._checks: dict[str, Callable[[], None]] = {}
        # Kreise, die der Zeitplan gerade an haben will, und wann er sie schaltete
        self._wanted: set[str] = set()
        self._on_sent: dict[str, datetime] = {}
        self._sun_cache: dict[tuple[str, date], datetime | None] = {}
        self.motion = MotionController(self)
        self._listeners: set[Callable[[], None]] = set()
        self._unsub: list[Callable[[], None]] = []
        self._unsub_timer: Callable[[], None] | None = None
        self._unsub_retry: Callable[[], None] | None = None
        self._started = False

    # ---------------------------------------------------------------- Aufbau

    @property
    def active_groups(self) -> list[str]:
        """Bereiche, denen mindestens ein Kreis zugeordnet ist."""
        return [group for group in GROUPS if self.members[group]]

    @property
    def entity_ids(self) -> list[str]:
        """Alle geschalteten Entitäten."""
        return [eid for group in GROUPS for eid in self.members[group]]

    async def async_setup(self) -> None:
        """Gespeicherte Einstellungen laden und Überwachung starten."""
        data = await self._store.async_load() or {}
        stored_groups = data.get("groups", {})
        for group in GROUPS:
            self.groups[group] = default_group(group) | stored_groups.get(group, {})
        self.circuits = data.get("circuits", {})
        self._applied = data.get("applied", {})
        self._soc = data.get("soc", {})
        self.motion.load(data.get("motion", {}))
        # Entfernte Kreise behalten ihre Zeiten, nicht aber den Schaltzustand.
        known = set(self.entity_ids)
        self._applied = {k: v for k, v in self._applied.items() if k in known}
        self._soc = {k: v for k, v in self._soc.items() if k in known}
        for eid in known:
            self.circuits[eid] = default_circuit() | self.circuits.get(eid, {})
        self._saved = self._fingerprint()

        if self.entity_ids:
            self._unsub.append(
                async_track_state_change_event(
                    self.hass, self.entity_ids, self._target_changed
                )
            )
        tracked = set(self.entity_ids)
        if self.soc_entity:
            tracked.add(self.soc_entity)
        for sub in self.entry.subentries.values():
            for value in sub.data.values():
                tracked.update(value if isinstance(value, list) else [value])
        if tracked:
            self._unsub.append(
                async_track_entity_registry_updated_event(
                    self.hass, tracked, self._registry_updated
                )
            )
        if self.soc_entity:
            self._unsub.append(
                async_track_state_change_event(
                    self.hass, self.soc_entity, self._soc_changed
                )
            )
        # Standort oder Zeitzone geändert: Sonnenzeiten neu berechnen
        self._unsub.append(
            self.hass.bus.async_listen(
                EVENT_CORE_CONFIG_UPDATE, self._location_changed
            )
        )
        self._unsub.append(async_at_started(self.hass, self._on_started))

    async def async_unload(self) -> None:
        """Überwachung beenden und Stand sichern."""
        self.motion.stop()
        self._started = False
        for unsub in self._unsub:
            unsub()
        self._unsub.clear()
        self._cancel_timers()
        # Offene Prüfungen vorziehen, sonst bliebe eine Lampe bei 1 % hängen
        for eid in list(self._checks):
            self._stop_check(eid)
            if any(self.is_leftover(lamp) for lamp in self.expand(eid)):
                try:
                    await self._finish_off(eid)
                except Exception as err:  # noqa: BLE001
                    _LOGGER.warning("%s nicht ausgeschaltet: %s", eid, err)
        # Einen laufenden Schaltvorgang noch zu Ende führen
        async with self._lock:
            if self._save_pending or self._fingerprint() != self._saved:
                await self._store.async_save(self._data_to_save())

    def _cancel_timers(self) -> None:
        for name in ("_unsub_timer", "_unsub_retry"):
            if unsub := getattr(self, name):
                unsub()
                setattr(self, name, None)

    @callback
    def _data_to_save(self) -> dict[str, Any]:
        self._saved = self._fingerprint()
        self._save_pending = False
        return self._data()

    def _fingerprint(self) -> tuple[str, str]:
        """Zum Vergleich, ob es überhaupt etwas zu sichern gibt."""
        data = self._data()
        motion = data["motion"]
        settings = [data["groups"], data["circuits"], motion["config"], motion["zones"]]
        state = [data["applied"], data["soc"], motion["held"], motion["last_motion"]]
        return json.dumps(settings, sort_keys=True), json.dumps(state, sort_keys=True)

    def _data(self) -> dict[str, Any]:
        return {
            "groups": self.groups,
            "circuits": self.circuits,
            "applied": self._applied,
            "soc": self._soc,
            "motion": self.motion.data(),
        }

    @callback
    def save(self) -> None:
        """Stand sichern, aber nur wenn sich etwas geändert hat."""
        settings, state = self._fingerprint()
        if settings != self._saved[0]:
            self._save_pending = True
            self._store.async_delay_save(self._data_to_save, SAVE_DELAY)
        elif state != self._saved[1] and not self._save_pending:
            self._save_pending = True
            self._store.async_delay_save(self._data_to_save, STATE_SAVE_DELAY)

    # ------------------------------------------------------------ Ereignisse

    async def _on_started(self, _hass: HomeAssistant) -> None:
        self._started = True
        # Erst der Zeitplan, damit die Melder wissen, welche Lampen ihm gehören
        await self.async_evaluate()
        await self.motion.async_start()

    @callback
    def _refresh(self, _event: Event | datetime | None = None) -> None:
        if self._started:
            self.entry.async_create_task(self.hass, self.async_evaluate())

    @callback
    def _location_changed(self, _event: Event) -> None:
        self._sun_cache.clear()
        self._refresh()

    @callback
    def _target_changed(self, event: Event) -> None:
        state = event.data["new_state"]
        if (
            event.data["entity_id"] in self._pending
            and state is not None
            and state.state != STATE_UNAVAILABLE
        ):
            self._refresh()

    @callback
    def _soc_changed(self, event: Event) -> None:
        old, new = event.data["old_state"], event.data["new_state"]
        if (old and old.state) != (new and new.state):
            self._refresh()

    @callback
    def _registry_updated(self, event: Event) -> None:
        """Entität wurde in Home Assistant umbenannt: Zuordnung mitnehmen."""
        old = event.data.get("old_entity_id")
        new = event.data["entity_id"]
        if event.data["action"] != "update" or not old or old == new:
            return
        for store in (self.circuits, self._applied, self._soc, self.motion.held):
            if old in store:
                store[new] = store.pop(old)

        def renamed(data: Mapping[str, Any]) -> dict[str, Any]:
            return {
                key: [new if eid == old else eid for eid in value]
                if isinstance(value, list)
                else (new if value == old else value)
                for key, value in data.items()
            }

        # Jede Änderung lädt die Integration über den Update-Listener neu.
        entries = self.hass.config_entries
        entries.async_update_entry(self.entry, options=renamed(self.entry.options))
        for sub in list(self.entry.subentries.values()):
            entries.async_update_subentry(self.entry, sub, data=renamed(sub.data))

    @callback
    def async_add_listener(self, listener: Callable[[], None]) -> Callable[[], None]:
        """Bei jeder Änderung benachrichtigen."""
        self._listeners.add(listener)
        return lambda: self._listeners.discard(listener)

    @callback
    def notify(self) -> None:
        """Oberfläche und Entitäten aktualisieren."""
        for listener in list(self._listeners):
            listener()
        async_dispatcher_send(self.hass, SIGNAL_UPDATE, self)

    # ------------------------------------------------------------ Berechnung

    def _sun(self, event: str, day: date) -> datetime | None:
        key = (event, day)
        if key not in self._sun_cache:
            if len(self._sun_cache) > 60:
                self._sun_cache.clear()
            self._sun_cache[key] = get_astral_event_date(self.hass, event, day)
        return self._sun_cache[key]

    def _schedule_of(self, group: str, eid: str) -> dict[str, Any]:
        circuit = self.circuits[eid]
        if circuit["mode"] == CIRCUIT_OWN and circuit["schedule"]:
            return circuit["schedule"]
        return self.groups[group]["schedule"]

    def _is_disabled(self, group: str, eid: str) -> bool:
        return (
            self.groups[group]["mode"] == MODE_OFF
            or self.circuits[eid]["mode"] == CIRCUIT_OFF
        )

    def _windows(self, group: str, eid: str, today: date) -> list[Window]:
        if self._is_disabled(group, eid):
            return []
        return self._windows_of(group, self._schedule_of(group, eid), today)

    def _windows_of(
        self, group: str, schedule: dict[str, Any], today: date
    ) -> list[Window]:
        """Fenster von gestern bis in einer Woche, damit jeder Wochentag vorkommt."""
        season = self.groups[group].get("season")
        days = [
            day
            for offset in range(-1, 8)
            if in_season(season, day := today + timedelta(days=offset))
        ]
        return build_windows(
            schedule, days, self._sun, dt_util.get_default_time_zone()
        )

    @property
    def soc_value(self) -> float | None:
        """Aktueller Ladestand oder None, wenn unbekannt."""
        return self.number_of(self.soc_entity) if self.soc_entity else None

    def number_of(self, entity_id: str) -> float | None:
        """Messwert einer Entität oder None, wenn unbekannt."""
        if not (state := self.hass.states.get(entity_id)):
            return None
        try:
            value = float(state.state)
        except ValueError:
            return None
        return value if math.isfinite(value) else None

    def _uses_soc(self, group: str) -> bool:
        return bool(self.soc_entity) and self.groups[group]["soc_enabled"]

    def _decide_soc(
        self, group: str, eid: str, windows: list[Window], now: datetime
    ) -> None:
        """Beim Beginn des Morgenfensters einmalig über den Akku entscheiden."""
        if not self._uses_soc(group):
            self._soc.pop(eid, None)
            return
        for window in windows:
            if window.slot != MORNING or not window.contains(now):
                continue
            day = window.day.isoformat()
            if self._soc.get(eid, {}).get("day") == day:
                return
            if (soc := self.soc_value) is not None:
                self._soc[eid] = {
                    "day": day,
                    "blocked": soc < self.groups[group]["soc_min"],
                }
            return

    def _blocked_day(self, eid: str) -> date | None:
        decision = self._soc.get(eid)
        if decision and decision["blocked"]:
            return date.fromisoformat(decision["day"])
        return None

    # --------------------------------------------------------------- Schalten

    async def async_evaluate(self) -> None:
        """Soll-Zustände berechnen, Änderungen schalten, Wecker neu stellen."""
        async with self._lock:
            if not self._started:
                return
            now = dt_util.utcnow()
            today = dt_util.as_local(now).date()
            jobs: list[tuple[str, bool]] = []
            edges: list[datetime] = []
            for group in GROUPS:
                for eid in self.members[group]:
                    windows = self._windows(group, eid, today)
                    self._decide_soc(group, eid, windows, now)
                    want = is_on(windows, now, self._blocked_day(eid))
                    edges += [
                        t for w in windows for t in (w.start, w.end) if t > now
                    ]
                    if want:
                        self._wanted.add(eid)
                        self._force_off.discard(eid)
                    else:
                        self._wanted.discard(eid)
                    if self._applied.get(eid) == want and eid not in self._force_off:
                        self._pending.discard(eid)
                    elif (
                        not want
                        and eid not in self._applied
                        and eid not in self._force_off
                    ):
                        # Neu angelegter Kreis: nichts ungefragt ausschalten
                        self._applied[eid] = False
                    else:
                        jobs.append((eid, want))
            self._arm_timer(now, edges)
            if jobs:
                await asyncio.gather(*(self._switch(eid, on) for eid, on in jobs))
            self._arm_retry()
            self.save()
        self.notify()

    async def _switch(self, eid: str, turn_on: bool) -> None:
        state = self.hass.states.get(eid)
        if state is None or state.state == STATE_UNAVAILABLE:
            self._mark_pending(eid, "nicht erreichbar")
            return
        forced = eid in self._force_off
        light = self.circuits[eid]["light"]
        fade = None if forced else self.groups[self.group_of(eid)]["fade"]
        try:
            if turn_on:
                self._on_sent[eid] = dt_util.utcnow()
                targets = self.motion.schedule_on(eid, light)
            elif forced:
                self._release(eid)
                targets = [eid]
            else:
                targets = await self.motion.schedule_off(eid)
            await asyncio.gather(
                *(
                    self.call(
                        target,
                        turn_on,
                        self.light_data(target, light) if turn_on else {},
                        fade,
                    )
                    for target in targets
                )
            )
        except Exception as err:  # noqa: BLE001 - ein Kreis darf andere nicht stoppen
            self._mark_pending(eid, str(err) or type(err).__name__)
            return
        self._applied[eid] = turn_on
        self._pending.discard(eid)
        self._force_off.discard(eid)

    def expand(self, eid: str, seen: frozenset[str] = frozenset()) -> list[str]:
        """Einzelne Lampen einer Gruppe, sonst die Entität selbst.

        Home Assistant-, Hue- und viele andere Gruppen nennen ihre Mitglieder.
        """
        state = self.hass.states.get(eid)
        if state is None or eid in seen:
            return [eid]
        found = state.attributes.get(ATTR_GROUP_ENTITIES) or state.attributes.get(
            ATTR_ENTITY_ID
        )
        if not isinstance(found, (list, tuple, set)):
            return [eid]
        members = [m for m in sorted(found) if m != eid and self.hass.states.get(m)]
        if not members or any(
            split_entity_id(m)[0] not in DOMAINS[CONF_LAMPS] for m in members
        ):
            return [eid]
        leaves = [leaf for m in members for leaf in self.expand(m, seen | {eid})]
        return list(dict.fromkeys(leaves))

    def _circuits_with(self, lamp: str) -> list[str]:
        """Kreise, zu denen die Lampe direkt oder über eine Gruppe gehört."""
        return [
            eid for eid in self.entity_ids if eid == lamp or lamp in self.expand(eid)
        ]

    def scheduled(self, lamp: str) -> dict[str, Any] | None:
        """Licht laut Zeitplan oder None, wenn er die Lampe nicht an haben will."""
        for eid in self._circuits_with(lamp):
            if eid in self._wanted:
                return self.light_data(lamp, self.circuits[eid]["light"])
        return None

    def off_by_hand(self, lamp: str) -> bool:
        """Ob jemand die Lampe ausgeschaltet hat, nachdem der Zeitplan sie anschaltete."""
        state = self.hass.states.get(lamp)
        sent = [
            when
            for eid in self._circuits_with(lamp)
            if eid in self._wanted and (when := self._on_sent.get(eid))
        ]
        return not sent or state is None or state.last_changed > max(sent)

    def is_changing(self, lamp: str) -> bool:
        """Ob die Lampe gerade weich gedimmt wird."""
        return lamp in self._checks or any(
            eid in self._checks for eid in self._circuits_with(lamp)
        )

    def _release(self, eid: str) -> None:
        for lamp in {eid, *self.expand(eid)}:
            self.motion.release(lamp)

    async def call(
        self,
        eid: str,
        turn_on: bool,
        light: dict[str, Any],
        fade: dict[str, Any] | None = None,
    ) -> None:
        """Lampe schalten. Befehle an dieselbe Lampe bleiben in Reihenfolge.

        Mit fade ändert sich nur die Helligkeit weich. Die Farbe wird vorher
        ohne Übergang gesetzt, bei ausgeschalteter Lampe auf 1 % Helligkeit.
        """
        async with self._lamp_locks.setdefault(eid, asyncio.Lock()):
            seconds = self._fade_seconds(eid, turn_on, light, fade)
            state = self.hass.states.get(eid)
            glowing = state is not None and state.state == STATE_ON
            self._stop_check(eid)
            now = dt_util.utcnow()
            for lamp in self.expand(eid):
                self._off_sent.pop(lamp, None)
                if not turn_on:
                    single = self.hass.states.get(lamp)
                    level = single.attributes.get(ATTR_BRIGHTNESS) if single else None
                    self._off_sent[lamp] = (now, level)
            if not turn_on:
                await self._service(
                    eid, False, {ATTR_TRANSITION: seconds} if seconds else {}
                )
                self._plan_check(eid, 0, seconds, self._check_off)
                return
            if not seconds:
                await self._service(eid, turn_on, light)
                return
            level = {k: v for k, v in light.items() if k in _BRIGHTNESS_KEYS}
            color = {k: v for k, v in light.items() if k not in _BRIGHTNESS_KEYS}
            if color:
                start = {} if glowing else {ATTR_BRIGHTNESS_PCT: 1}
                await self._service(eid, True, {**start, **color, ATTR_TRANSITION: 0})
            await self._service(eid, True, {**level, ATTR_TRANSITION: seconds})
            self._plan_check(eid, 0, seconds, partial(self._check_on, level))

    def _plan_check(
        self,
        eid: str,
        attempt: int,
        seconds: int,
        check: Callable[[str, int], Coroutine[Any, Any, None]],
    ) -> None:
        @callback
        def due(_now: datetime) -> None:
            self._checks.pop(eid, None)
            self.entry.async_create_task(self.hass, check(eid, attempt))

        self._checks[eid] = async_call_later(
            self.hass, seconds + CHECK_DELAYS[attempt], due
        )

    def _stop_check(self, eid: str) -> None:
        if cancel := self._checks.pop(eid, None):
            cancel()

    async def _check_off(self, eid: str, attempt: int) -> None:
        """Ist die Lampe noch an, ohne Übergang ausschalten."""
        async with self._lamp_locks.setdefault(eid, asyncio.Lock()):
            # Inzwischen neu geschaltet
            if eid in self._checks:
                return
            try:
                if not await self._finish_off(eid):
                    return
            except Exception as err:  # noqa: BLE001 - nächster Versuch folgt
                _LOGGER.debug("%s: Ausschalten wiederholen: %s", eid, err)
            if attempt + 1 < len(CHECK_DELAYS):
                self._plan_check(eid, attempt + 1, 0, self._check_off)
            else:
                _LOGGER.warning("%s reagiert nicht auf Ausschalten", eid)

    async def _finish_off(self, eid: str) -> bool:
        """Hängen gebliebene Lampen ohne Übergang ausschalten. False: alles aus."""
        lamps = self.expand(eid)
        left = [lamp for lamp in lamps if self.is_leftover(lamp)]
        for target in [eid] if len(left) == len(lamps) else left:
            await self._service(target, False, {})
        return bool(left)

    async def _check_on(self, level: dict[str, Any], eid: str, _attempt: int) -> None:
        """Ist die Lampe beim weichen Einschalten fast dunkel hängen geblieben?"""
        async with self._lamp_locks.setdefault(eid, asyncio.Lock()):
            state = self.hass.states.get(eid)
            if eid in self._checks or state is None or state.state != STATE_ON:
                return
            target = level.get(ATTR_BRIGHTNESS, level.get(ATTR_BRIGHTNESS_PCT, 0) * 2.55)
            now = state.attributes.get(ATTR_BRIGHTNESS)
            if now is None or now > DIM_LEVEL or target <= DIM_LEVEL:
                return
            try:
                await self._service(eid, True, level)
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("%s: Helligkeit nicht gesetzt: %s", eid, err)

    async def _service(self, eid: str, turn_on: bool, data: dict[str, Any]) -> None:
        await self.hass.services.async_call(
            "light" if data else "homeassistant",
            SERVICE_TURN_ON if turn_on else SERVICE_TURN_OFF,
            {ATTR_ENTITY_ID: eid, **data},
            blocking=True,
        )

    def _fade_seconds(
        self,
        eid: str,
        turn_on: bool,
        light: dict[str, Any],
        fade: dict[str, Any] | None,
    ) -> int:
        """Dauer des Übergangs oder 0, wenn direkt geschaltet wird."""
        state = self.hass.states.get(eid)
        if not fade or not fade["enabled"] or not state or not eid.startswith("light."):
            return 0
        features = state.attributes.get(ATTR_SUPPORTED_FEATURES) or 0
        if not features & LightEntityFeature.TRANSITION:
            return 0
        if turn_on:
            return fade["on"] if light.keys() & _BRIGHTNESS_KEYS else 0
        # Viele Lampen merken sich nach weichem Ausgehen die letzte, sehr geringe
        # Helligkeit. Kreise mit "Wie zuletzt" gingen danach fast dunkel an.
        if any(
            self.circuits[circuit]["light"]["brightness"] is None
            for lamp in self.expand(eid)
            for circuit in self._circuits_with(lamp)
        ):
            return 0
        return fade["off"]

    def is_leftover(self, eid: str) -> bool:
        """Ob die Lampe nur noch an ist, weil sie unserem Aus nicht gefolgt ist.

        Wer sie danach neu einschaltet oder heller stellt, will sie anhaben.
        """
        state, sent = self.hass.states.get(eid), self._off_sent.get(eid)
        if sent is None or state is None or state.state != STATE_ON:
            return False
        when, before = sent
        if state.last_changed >= when:
            return False
        now = state.attributes.get(ATTR_BRIGHTNESS)
        return before is None or now is None or now <= before

    def is_lit(self, eid: str) -> bool:
        """Ob die Lampe (bei Gruppen jede) leuchtet und auch leuchten soll."""
        return all(
            (state := self.hass.states.get(lamp)) is not None
            and state.state == STATE_ON
            and not self.is_leftover(lamp)
            for lamp in self.expand(eid)
        )

    async def _by_hand(self, eid: str, turn_on: bool) -> None:
        self._release(eid)
        await self.call(eid, turn_on, self.light_data(eid) if turn_on else {})

    def light_data(
        self, eid: str, light: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Helligkeit und Farbe, soweit die Lampe sie unterstützt."""
        state = self.hass.states.get(eid)
        if state is None or not eid.startswith("light."):
            return {}
        light = light or self.circuits[eid]["light"]
        modes = state.attributes.get(ATTR_SUPPORTED_COLOR_MODES) or []
        data: dict[str, Any] = {}
        if light["brightness"] is not None and brightness_supported(modes):
            data[ATTR_BRIGHTNESS_PCT] = light["brightness"]
        if not (color := light["color"]):
            return data
        if color["type"] == "temp" and ColorMode.COLOR_TEMP in modes:
            low = state.attributes.get(ATTR_MIN_COLOR_TEMP_KELVIN) or 1000
            high = state.attributes.get(ATTR_MAX_COLOR_TEMP_KELVIN) or 12000
            data[ATTR_COLOR_TEMP_KELVIN] = max(low, min(high, color["kelvin"]))
        elif color["type"] == "rgb" and color_supported(modes):
            data[ATTR_RGB_COLOR] = color["rgb"]
        return data

    async def async_manual(self, eid: str, turn_on: bool) -> None:
        """Von Hand schalten. Der Zeitplan bleibt davon unberührt."""
        await self._by_hand(eid, turn_on)
        self.save()
        self.notify()

    async def async_manual_group(self, group: str, turn_on: bool) -> None:
        """Alle Lampen eines Bereichs von Hand schalten.

        Lampen, die schon leuchten, behalten beim Einschalten ihr Licht.
        """
        targets = [
            eid
            for eid in self.members[group]
            if (state := self.hass.states.get(eid))
            and state.state != STATE_UNAVAILABLE
            and not (turn_on and self.is_lit(eid))
        ]
        results = await asyncio.gather(
            *(self._by_hand(eid, turn_on) for eid in targets), return_exceptions=True
        )
        self.save()
        self.notify()
        failed = [
            eid
            for eid, result in zip(targets, results, strict=True)
            if isinstance(result, Exception)
        ]
        if failed:
            raise HomeAssistantError(f"Nicht geschaltet: {', '.join(failed)}")

    def _mark_pending(self, eid: str, reason: str) -> None:
        if eid not in self._pending:
            _LOGGER.warning("%s nicht geschaltet, wird nachgeholt: %s", eid, reason)
        self._pending.add(eid)

    def _arm_timer(self, now: datetime, edges: Iterable[datetime]) -> None:
        if self._unsub_timer:
            self._unsub_timer()
        midnight = dt_util.as_utc(
            dt_util.start_of_local_day(dt_util.as_local(now).date() + timedelta(days=1))
        )
        self._unsub_timer = async_track_point_in_utc_time(
            self.hass, self._timer_fired, min([midnight, *edges])
        )

    @callback
    def _timer_fired(self, _now: datetime) -> None:
        self._unsub_timer = None
        self._refresh()

    def _arm_retry(self) -> None:
        if self._unsub_retry:
            self._unsub_retry()
            self._unsub_retry = None
        if self._pending:
            self._unsub_retry = async_call_later(
                self.hass, RETRY_DELAY, self._retry_fired
            )

    @callback
    def _retry_fired(self, _now: datetime) -> None:
        self._unsub_retry = None
        self._refresh()

    # ---------------------------------------------------------- Einstellungen

    async def async_update_group(self, group: str, changes: dict[str, Any]) -> None:
        """Einstellungen eines Bereichs ändern."""
        config = self.groups[group]
        config.update(deepcopy(changes))
        if changes.keys() & {"soc_enabled", "soc_min"}:
            for eid in self.members[group]:
                self._soc.pop(eid, None)
        if "mode" in changes:
            self._set_force_off(self.members[group], changes["mode"] == MODE_OFF)
        await self.async_evaluate()

    async def async_update_circuit(self, eid: str, changes: dict[str, Any]) -> None:
        """Einstellungen eines Kreises ändern."""
        circuit = self.circuits[eid]
        circuit.update(deepcopy(changes))
        if circuit["mode"] == CIRCUIT_OWN and not circuit["schedule"]:
            circuit["schedule"] = deepcopy(
                self.groups[self.group_of(eid)]["schedule"]
            )
        if "mode" in changes:
            self._set_force_off([eid], changes["mode"] == CIRCUIT_OFF)
        await self.async_evaluate()
        # Leuchtet die Lampe gerade, ist die neue Einstellung sofort zu sehen.
        state = self.hass.states.get(eid)
        if (
            "light" in changes
            and state
            and state.state == STATE_ON
            and not self.motion.holds(eid)
        ):
            if light := self.light_data(eid):
                try:
                    await self.call(eid, True, light)
                except Exception as err:  # noqa: BLE001 - gespeichert ist es trotzdem
                    _LOGGER.warning("%s: Licht nicht übernommen: %s", eid, err)

    def _set_force_off(self, eids: Iterable[str], off: bool) -> None:
        """Die Betriebsart Aus schaltet auch von Hand eingeschaltete Lampen aus."""
        if off:
            self._force_off.update(eids)
        else:
            self._force_off.difference_update(eids)

    def group_of(self, eid: str) -> str:
        """Bereich eines Kreises."""
        return next(group for group in GROUPS if eid in self.members[group])

    # ---------------------------------------------------------------- Ausgabe

    def next_of(self, group: str) -> dict[str, Any] | None:
        """Nächste Schaltung eines Bereichs mit den betroffenen Kreisen."""
        now = dt_util.utcnow()
        today = dt_util.as_local(now).date()
        upcoming: list[tuple[datetime, bool, str]] = []
        for eid in self.members[group]:
            windows = self._windows(group, eid, today)
            if change := next_change(windows, now, self._blocked_day(eid)):
                upcoming.append((*change, eid))
        if not upcoming:
            return None
        at = min(item[0] for item in upcoming)
        return {
            "at": at,
            "on": [eid for when, on, eid in upcoming if when == at and on],
            "off": [eid for when, on, eid in upcoming if when == at and not on],
        }

    def _preview(self, schedule: dict[str, Any], today: date) -> dict[str, Any]:
        """Was die Einstellung heute konkret bedeutet."""
        result: dict[str, Any] = {}
        if alt := schedule.get("alt"):
            result["alt"] = self._preview(alt, today)
        result["alt_today"] = uses_alt(schedule, today)
        for slot in SLOTS:
            start, end, valid = resolve_slot(
                slot,
                schedule[slot],
                today,
                self._sun,
                dt_util.get_default_time_zone(),
            )
            result[slot] = {
                "on": start.isoformat() if start else None,
                "off": end.isoformat() if end else None,
                "valid": valid,
            }
        return result

    def snapshot(self) -> dict[str, Any]:
        """Kompletter Stand für die Oberfläche."""
        now = dt_util.utcnow()
        today = dt_util.as_local(now).date()
        day_start = dt_util.as_utc(dt_util.start_of_local_day(today))
        day_end = dt_util.as_utc(
            dt_util.start_of_local_day(today + timedelta(days=1))
        )
        sunrise, sunset = self._sun("sunrise", today), self._sun("sunset", today)
        groups = []
        for group in GROUPS:
            config = self.groups[group]
            circuits = []
            for eid in self.members[group]:
                circuit = self.circuits[eid]
                windows = self._windows(group, eid, today)
                blocked = self._blocked_day(eid)
                change = next_change(windows, now, blocked)
                own = circuit["schedule"]
                circuits.append(
                    {
                        "entity_id": eid,
                        "name": circuit["name"],
                        "mode": circuit["mode"],
                        "schedule": own,
                        "light": circuit["light"],
                        "preview": self._preview(own, today) if own else None,
                        "desired": is_on(windows, now, blocked),
                        "soc_blocked": any(
                            w.contains(now)
                            and w.slot == MORNING
                            and w.day == blocked
                            for w in windows
                        ),
                        "pending": eid in self._pending,
                        "by_motion": self.motion.holds(eid),
                        "permanent": any(
                            self.motion.is_permanent(lamp) for lamp in self.expand(eid)
                        ),
                        "next": {"at": change[0].isoformat(), "on": change[1]}
                        if change
                        else None,
                        "windows": [
                            {
                                "start": w.start.isoformat(),
                                "end": w.end.isoformat(),
                                "blocked": w.slot == MORNING and w.day == blocked,
                            }
                            for w in windows
                            if w.end > day_start and w.start < day_end
                        ],
                    }
                )
            upcoming = self.next_of(group)
            groups.append(
                {
                    "id": group,
                    "name": GROUP_NAMES[group],
                    "mode": config["mode"],
                    "auto": config["mode"] == MODE_AUTO,
                    "soc_enabled": config["soc_enabled"],
                    "soc_min": config["soc_min"],
                    "schedule": config["schedule"],
                    "fade": config["fade"],
                    "season": config.get("season"),
                    "paused": not in_season(config.get("season"), today),
                    "preview": self._preview(config["schedule"], today),
                    "windows": [
                        {"start": w.start.isoformat(), "end": w.end.isoformat()}
                        for w in self._windows_of(group, config["schedule"], today)
                        if w.end > day_start and w.start < day_end
                    ],
                    "next": upcoming and {**upcoming, "at": upcoming["at"].isoformat()},
                    "circuits": circuits,
                }
            )
        return {
            "day_start": day_start.isoformat(),
            "day_end": day_end.isoformat(),
            "sunrise": sunrise.isoformat() if sunrise else None,
            "sunset": sunset.isoformat() if sunset else None,
            "soc_entity": self.soc_entity,
            "soc": self.soc_value,
            "groups": groups,
            "motion": self.motion.snapshot(),
        }
