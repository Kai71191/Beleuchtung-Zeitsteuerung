"""Reine Zeitlogik, ohne Abhängigkeit von Home Assistant.

Regeln für ein Zeitfenster eines Tages:
* Liegt die Aus-Zeit nach der Ein-Zeit, gilt das Fenster.
* Abends darf es über Mitternacht gehen: Eine Aus-Zeit vor 12 Uhr mittags
  (z. B. 01:00 oder Sonnenaufgang) meint dann den nächsten Tag.
* Sonst entfällt das Fenster an diesem Tag. Beispiel: "06:00 bis
  Sonnenaufgang" im Juni, wenn die Sonne schon um 05:15 aufgeht.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from typing import Any

from .const import EVENING, MORNING, SLOTS, TYPE_TIME

type SunFunc = Callable[[str, date], datetime | None]


@dataclass(frozen=True, slots=True)
class Window:
    """Ein konkretes Einschaltfenster (Zeiten in UTC)."""

    slot: str
    day: date
    start: datetime
    end: datetime

    def contains(self, moment: datetime) -> bool:
        """Ob das Fenster zu diesem Zeitpunkt aktiv ist."""
        return self.start <= moment < self.end


def resolve_point(
    point: dict[str, Any], day: date, sun: SunFunc, tz: tzinfo
) -> datetime | None:
    """Rechnet einen Schaltpunkt für einen Tag in UTC um."""
    if point["type"] == TYPE_TIME:
        local = datetime.combine(day, time.fromisoformat(point["time"]), tzinfo=tz)
        return local.astimezone(UTC)
    event = sun(point["type"], day)
    if event is None:
        return None
    return event.astimezone(UTC).replace(microsecond=0) + timedelta(
        minutes=point["offset"]
    )


def resolve_slot(
    slot: str, config: dict[str, Any], day: date, sun: SunFunc, tz: tzinfo
) -> tuple[datetime | None, datetime | None, bool]:
    """Liefert Ein, Aus und ob das Fenster an diesem Tag gültig ist."""
    start = resolve_point(config["on"], day, sun, tz)
    end = resolve_point(config["off"], day, sun, tz)
    if start is None or end is None:
        return start, end, False
    if end <= start and slot == EVENING and end.astimezone(tz).hour < 12:
        end = resolve_point(config["off"], day + timedelta(days=1), sun, tz)
        if end is None:
            return start, end, False
    return start, end, end > start


def uses_alt(schedule: dict[str, Any], day: date) -> bool:
    """Ob an diesem Wochentag die abweichenden Zeiten gelten."""
    alt = schedule.get("alt")
    return bool(alt and alt["enabled"] and day.weekday() in alt["days"])


def times_of(schedule: dict[str, Any], day: date) -> dict[str, Any]:
    """Morgens und Abends, wie sie an diesem Tag gelten."""
    return schedule["alt"] if uses_alt(schedule, day) else schedule


def build_windows(
    schedule: dict[str, Any], days: Iterable[date], sun: SunFunc, tz: tzinfo
) -> list[Window]:
    """Alle gültigen Fenster der angegebenen Tage."""
    windows = []
    for day in days:
        times = times_of(schedule, day)
        for slot in SLOTS:
            config = times[slot]
            if not config["enabled"]:
                continue
            start, end, valid = resolve_slot(slot, config, day, sun, tz)
            if valid and start and end:
                windows.append(Window(slot, day, start, end))
    return windows


def in_season(season: dict[str, Any] | None, day: date) -> bool:
    """Ob der Tag im Zeitraum liegt. Er darf über den Jahreswechsel gehen."""
    if not season or not season["enabled"]:
        return True
    today, start, end = day.strftime("%m-%d"), season["start"], season["end"]
    if start <= end:
        return start <= today <= end
    return today >= start or today <= end


def is_on(
    windows: Iterable[Window], moment: datetime, blocked_day: date | None = None
) -> bool:
    """Soll-Zustand. Das Morgenfenster von blocked_day bleibt dunkel (Akku)."""
    return any(
        w.contains(moment)
        and not (w.slot == MORNING and w.day == blocked_day)
        for w in windows
    )


def next_change(
    windows: list[Window], moment: datetime, blocked_day: date | None = None
) -> tuple[datetime, bool] | None:
    """Nächster Zeitpunkt, an dem sich der Soll-Zustand ändert."""
    current = is_on(windows, moment, blocked_day)
    for edge in sorted({t for w in windows for t in (w.start, w.end) if t > moment}):
        state = is_on(windows, edge, blocked_day)
        if state != current:
            return edge, state
    return None
