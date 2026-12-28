"""Andere Zeiten an bestimmten Wochentagen. 26.12.2026 ist ein Samstag."""
from copy import deepcopy
from .conftest import A, S

T = lambda t: {"type": "time", "time": t, "offset": 0}
def with_alt(schedule, days, on="20:00", off="21:00", morning=False, enabled=True):
    s = deepcopy(schedule); alt = deepcopy({k: s[k] for k in ("morning", "evening")})
    alt["morning"]["enabled"] = morning; alt["evening"] |= {"enabled": True, "on": T(on), "off": T(off)}
    return s | {"alt": alt | {"enabled": enabled, "days": days}}

async def test_weekend_times(env):
    m = await env.start(); g = m.groups["aussen"]
    assert "alt" not in g["schedule"]
    await m.async_update_group("aussen", {"schedule": with_alt(g["schedule"], [5, 6])})
    s = m.snapshot()["groups"][0]; assert s["preview"]["alt_today"] and len(s["windows"]) == 1
    await env.go("2026-12-26T16:10:00"); assert env.on(*A, *S) == S
    await env.go("2026-12-26T20:00:01"); assert env.on(*A) == A
    await env.go("2026-12-26T21:00:01"); assert env.on(*A) == []
    await env.go("2026-12-27T06:30:00"); assert env.on(*A) == []          # So morgens aus
    await env.go("2026-12-28T06:30:00"); assert env.on(*A) == A           # Mo normal
    await env.go("2026-12-28T09:00:00"); await env.go("2026-12-28T16:10:00"); assert env.on(*A) == A

async def test_day_of_start_counts_over_midnight(env):
    m = await env.start(); s = m.groups["aussen"]["schedule"]
    await m.async_update_group("aussen", {"schedule": with_alt(s, [5], "22:00", "01:00")})
    await env.go("2026-12-26T22:00:01"); await env.go("2026-12-27T00:30:00"); assert env.on(*A) == A
    await env.go("2026-12-27T01:00:01"); assert env.on(*A) == []

async def test_own_circuit_and_disabled(env):
    m = await env.start(); s = m.groups["aussen"]["schedule"]
    await m.async_update_circuit(A[0], {"mode": "own", "schedule": with_alt(s, [5, 6])})
    await m.async_update_circuit(A[1], {"mode": "own", "schedule": with_alt(s, [5, 6], enabled=False)})
    await env.go("2026-12-26T16:10:00"); assert env.on(*A) == A[1:]

async def test_next_switch_found_days_later(env):
    m = await env.start(aussen=[A[0]], saison=[]); s = deepcopy(m.groups["aussen"]["schedule"])
    s["morning"]["enabled"] = s["evening"]["enabled"] = False
    await m.async_update_group("aussen", {"schedule": with_alt(s, [4])})       # nur freitags
    assert m.next_of("aussen")["at"].isoformat() == "2027-01-01T19:00:00+00:00"

async def test_ws_rejects_bad_days(env, hass_ws_client):
    m = await env.start(); ws = await hass_ws_client(env.hass); s = m.groups["aussen"]["schedule"]
    async def send(sch): await ws.send_json_auto_id({"type": "aussenbeleuchtung/update_group", "group": "aussen", "schedule": sch}); return (await ws.receive_json())["success"]
    assert await send(with_alt(s, [0, 6])) and await send(with_alt(s, [])) and await send(s)
    assert not await send(with_alt(s, [7])) and not await send(with_alt(s, [1, 1]))
