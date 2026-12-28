from copy import deepcopy
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo
from custom_components.aussenbeleuchtung.const import default_schedule
from custom_components.aussenbeleuchtung.schedule import build_windows, is_on, next_change

TZ = ZoneInfo("Europe/Berlin")
def sun_of(rise, sett):
    def sun(event, day):
        h, m = map(int, (rise if event == "sunrise" else sett).split(":"))
        return datetime(day.year, day.month, day.day, h, m, tzinfo=TZ)
    return sun
WINTER, SUMMER = sun_of("08:15", "16:00"), sun_of("04:50", "21:30")
def T(t, **k): return {"type": "time", "time": t, "offset": 0}
def S(e, o=0): return {"type": e, "time": "00:00", "offset": o}
def win(slot, on, off, sun, day=date(2026, 12, 26)):
    s = default_schedule()
    for k in s: s[k]["enabled"] = k == slot
    s[slot].update(on=on, off=off)
    return [(w.start.astimezone(TZ).strftime("%d %H:%M"), w.end.astimezone(TZ).strftime("%d %H:%M")) for w in build_windows(s, [day], sun, TZ)]

def test_basic():
    assert win("evening", S("sunset"), S("sunset", 120), WINTER) == [("26 16:00", "26 18:00")]
    assert win("morning", T("06:00"), S("sunrise", -15), WINTER) == [("26 06:00", "26 08:00")]
def test_morning_skipped_in_summer():
    assert win("morning", T("06:00"), S("sunrise"), SUMMER) == []
def test_over_midnight():
    assert win("evening", S("sunset"), T("01:00"), WINTER) == [("26 16:00", "27 01:00")]
    assert win("evening", S("sunset"), T("00:00"), WINTER) == [("26 16:00", "27 00:00")]
    assert win("evening", S("sunset"), S("sunrise"), WINTER) == [("26 16:00", "27 08:15")]
    assert win("evening", S("sunset", 60), S("sunset", 540), SUMMER) == [("26 22:30", "27 06:30")]
def test_evening_never_burns_all_day():
    # Untergang 21:30 + 60 min = 22:30, Aus um 22:00
    assert win("evening", S("sunset", 60), T("22:00"), SUMMER) == []
def test_polar_and_dst():
    assert win("evening", S("sunset"), T("22:00"), lambda e, d: None) == []
    s = default_schedule(); s["evening"].update(on=T("20:00"), off=T("06:00")); s["morning"]["enabled"] = False
    w = build_windows(s, [date(2026, 10, 24)], WINTER, TZ)[0]
    assert w.end - w.start == timedelta(hours=11)
def test_next_change():
    s = default_schedule()
    w = build_windows(s, [date(2026, 12, 26), date(2026, 12, 27)], WINTER, TZ)
    now = datetime(2026, 12, 26, 12, tzinfo=TZ)
    assert next_change(w, now) == (datetime(2026, 12, 26, 15, tzinfo=UTC), True)
    m = datetime(2026, 12, 27, 7, tzinfo=TZ)
    assert is_on(w, m) and not is_on(w, m, date(2026, 12, 27))
