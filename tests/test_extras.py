"""Saison-Zeitraum, weitere Melder, Sperre und weiches Dimmen."""
from copy import deepcopy
from datetime import date
import pytest
from homeassistant.components.light import ColorMode, LightEntity, LightEntityFeature
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import setup_test_component_platform
from custom_components.aussenbeleuchtung.schedule import in_season
from .conftest import A, S
from .test_motion import BWM, LUX, Rig, rig  # noqa: F401

FADE = {"supported_features": 32}
OWN = {"brightness": 40, "color": {"type": "temp", "kelvin": 2700}}

def test_in_season():
    w = {"enabled": True, "start": "11-01", "end": "01-31"}
    d = lambda m, t: date(2026, m, t)
    assert [in_season(w, d(*x)) for x in ((10, 31), (11, 1), (12, 24), (1, 31), (2, 1), (7, 1))] == [False, True, True, True, False, False]
    s = {"enabled": True, "start": "06-01", "end": "08-31"}
    assert [in_season(s, d(*x)) for x in ((5, 31), (6, 1), (8, 31), (9, 1))] == [False, True, True, False]
    assert in_season({"enabled": True, "start": "12-24", "end": "12-24"}, d(12, 24)) and in_season(w | {"enabled": False}, d(7, 1)) and in_season(None, d(7, 1))

async def test_everything_is_off_by_default(env):
    m = await env.start(); s = m.snapshot()
    assert "season" not in m.groups["aussen"] and not m.groups["saison"]["season"]["enabled"]
    assert not any(g["fade"]["enabled"] or g["paused"] for g in s["groups"]) and not s["motion"]["fade"]["enabled"]

async def test_season_only_for_season_group(env, freezer):
    m = await env.start()
    await m.async_update_group("saison", {"season": {"enabled": True, "start": "11-01", "end": "12-26"}})
    await env.go("2026-12-26T16:10:00"); assert env.on(*A, *S) == A + S       # letzter Tag zählt mit
    await env.go("2026-12-26T18:10:00"); assert env.on(*A, *S) == []
    await env.go("2026-12-27T00:00:01"); s = m.snapshot()["groups"][1]
    assert s["paused"] and s["next"] is None and s["circuits"][0]["windows"] == []
    await env.go("2026-12-27T16:10:00"); assert env.on(*A, *S) == A
    await m.async_update_group("saison", {"season": {"enabled": False, "start": "11-01", "end": "12-26"}}); assert env.on(*S) == S
    await m.async_update_group("saison", {"season": {"enabled": True, "start": "11-01", "end": "12-26"}}); assert env.on(*S) == []

async def test_season_last_evening_over_midnight(env):
    m = await env.start()
    sch = deepcopy(m.groups["saison"]["schedule"]); sch["evening"]["off"] = {"type": "time", "time": "01:00", "offset": 0}
    await m.async_update_group("saison", {"schedule": sch, "season": {"enabled": True, "start": "11-01", "end": "12-26"}})
    await env.go("2026-12-26T16:10:00"); await env.go("2026-12-27T00:30:00"); assert env.on(*S) == S
    await env.go("2026-12-27T01:00:01"); assert env.on(*S) == []

async def test_more_sensors(rig, env):
    await rig.start(sub_extra={"motion_extra": ["binary_sensor.zwei"]}); h = rig.hass
    h.states.async_set("binary_sensor.zwei", "off")
    await rig.set("binary_sensor.zwei", "on"); assert rig.on()
    await rig.set("binary_sensor.zwei", "off"); await env.go("2026-12-26T12:02:00"); await rig.move()   # startet neu
    await env.go("2026-12-26T12:04:00"); assert rig.on()
    await rig.set("binary_sensor.zwei", "on"); await rig.move(False)
    await env.go("2026-12-26T12:09:00"); assert rig.on()                      # Sensor zwei meldet noch
    await rig.set("binary_sensor.zwei", "off"); assert not rig.on()

async def test_blocker(rig, env):
    await rig.start(sub_extra={"blocker": "input_boolean.party"}); B = "input_boolean.party"
    await rig.move(); assert rig.on()                                         # Entität fehlt: keine Sperre
    await rig.set(B, "on"); assert rig.on()                                   # Licht geht normal aus
    await env.go("2026-12-26T12:03:01"); assert not rig.on()
    await rig.move(False); await rig.move(); assert not rig.on()
    assert rig.mo.snapshot()["zones"][0]["blocked"] and rig.mo.zones["z1"].last_motion.startswith("2026-12-26T11:03")
    await rig.set(B, "off"); assert rig.on()                                  # Bewegung hält noch an
    await rig.move(False); await env.go("2026-12-26T12:10:00"); assert not rig.on()
    await rig.mo.async_update_zone("z1", {"block_when": "off"}); await rig.move(); assert not rig.on()
    await rig.move(False); await rig.set(B, "unavailable"); await rig.move(); assert rig.on()

async def test_fade_schedule_brightness_only(rig, env):
    await rig.start(lamps=("light.x",), circuits=("light.m", "light.alt"), attrs=FADE)
    m = env.m; rig.hass.states.async_set("light.alt", "off", {"supported_color_modes": ["brightness"]})
    for e in ("light.m", "light.alt"): await m.async_update_circuit(e, {"light": OWN})
    await m.async_update_group("aussen", {"fade": {"enabled": True, "on": 4, "off": 9}})
    await env.go("2026-12-26T16:10:00"); c = rig.take()
    # Farbe zuerst ohne Übergang bei 1 %, dann nur die Helligkeit weich
    assert [x[2] for x in c if x[1] == "light.m"] == [{"brightness_pct": 1, "color_temp_kelvin": 2700, "transition": 0}, {"brightness_pct": 40, "transition": 4}]
    assert [x[2] for x in c if x[1] == "light.alt"] == [{"brightness_pct": 40}]   # Lampe ohne Übergang: direkt
    await env.go("2026-12-26T18:10:00"); assert ("turn_off", "light.m", {"transition": 9}) in rig.take()
    # "Wie zuletzt" wird nicht weich ausgeschaltet, sonst bliebe die Lampe dunkel
    await m.async_update_circuit("light.m", {"light": {"brightness": None, "color": None}})
    await env.go("2026-12-27T06:00:01"); await env.go("2026-12-27T08:30:00")
    assert all("transition" not in x[2] for x in rig.take())
    # Betriebsart Aus und Schalten von Hand wirken sofort
    await m.async_update_circuit("light.m", {"light": OWN}); await m.async_manual("light.m", True)
    await m.async_update_group("aussen", {"mode": "off"}); assert all("transition" not in x[2] for x in rig.take())

async def test_fade_motion_and_return_while_fading(rig, env, freezer):
    await rig.start(attrs=FADE); await rig.mo.async_update({"fade": {"enabled": True, "on": 1, "off": 10}})
    await rig.move(); assert rig.take()[-1] == ("turn_on", "light.m", {"brightness_pct": 100, "transition": 1})
    async def slow(c): rig.calls.append(("turn_off", "light.m", {k: v for k, v in c.data.items() if k != "entity_id"}))
    rig.hass.services.async_register("light", "turn_off", slow)               # meldet beim Ausgehen noch "an"
    await rig.move(False); await env.go("2026-12-26T12:03:01"); assert rig.take() == [("turn_off", "light.m", {"transition": 10})]
    await env.go("2026-12-26T12:03:05"); await rig.move()
    assert rig.take()[-1] == ("turn_on", "light.m", {"brightness_pct": 100, "transition": 1})
    await rig.move(False); await env.go("2026-12-26T12:06:10"); assert rig.take()[-1] == ("turn_off", "light.m", {"transition": 10})

async def test_real_light_entity_accepts_calls(env):
    log = []
    class Lamp(LightEntity):
        _attr_name = "echt"; _attr_unique_id = "e"; _attr_should_poll = False
        _attr_supported_color_modes = {ColorMode.COLOR_TEMP, ColorMode.HS}; _attr_color_mode = ColorMode.COLOR_TEMP
        _attr_supported_features = LightEntityFeature.TRANSITION; _attr_is_on = False
        async def async_turn_on(self, **k): log.append(("on", k)); self._attr_is_on = True; self.async_write_ha_state()
        async def async_turn_off(self, **k): log.append(("off", k)); self._attr_is_on = False; self.async_write_ha_state()
    setup_test_component_platform(env.hass, "light", [Lamp()])
    assert await async_setup_component(env.hass, "light", {"light": {"platform": "test"}}); await env.hass.async_block_till_done()
    m = await env.start(aussen=["light.echt"], saison=[])
    await m.async_update_circuit("light.echt", {"light": OWN}); await m.async_update_group("aussen", {"fade": {"enabled": True, "on": 4, "off": 9}})
    await env.go("2026-12-26T16:10:00"); await env.go("2026-12-26T18:10:00")
    assert [(a, k.get("brightness"), k.get("color_temp_kelvin"), k.get("transition")) for a, k in log] == [("on", 3, 2700, 0), ("on", 102, None, 4), ("off", None, None, 9)]

async def test_ws_and_old_storage(env, hass_ws_client, hass_storage):
    hass_storage["aussenbeleuchtung"] = {"version": 1, "minor_version": 1, "key": "aussenbeleuchtung", "data": {"groups": {"saison": {"mode": "auto", "soc_min": 12}}, "motion": {"config": {"mode": "off"}}}}
    m = await env.start(); assert m.groups["saison"]["soc_min"] == 12 and "fade" in m.groups["saison"] and m.motion.config["mode"] == "off" and "fade" in m.motion.config
    ws = await hass_ws_client(env.hass)
    async def send(**k): await ws.send_json_auto_id(k); return (await ws.receive_json())["success"]
    G = "aussenbeleuchtung/update_group"; sea = {"enabled": True, "start": "11-01", "end": "02-29"}; f = {"enabled": True, "on": 0, "off": 300}
    assert await send(type=G, group="saison", season=sea, fade=f) and await send(type="aussenbeleuchtung/update_motion", fade=f)
    assert not await send(type=G, group="aussen", season=sea) and not await send(type=G, group="saison", season=sea | {"end": "02-30"})
    assert not await send(type=G, group="saison", fade=f | {"on": 301})

async def test_open_view_survives_reload(env, hass_ws_client):
    await env.start(); h = env.hass; ws = await hass_ws_client(h)
    await ws.send_json_auto_id({"type": "aussenbeleuchtung/subscribe"}); await ws.receive_json(); await ws.receive_json()
    h.config_entries.async_update_entry(env.entry, options=dict(env.entry.options) | {"aussen": A[:2]}); await h.async_block_till_done()
    assert len((await ws.receive_json())["event"]["groups"][0]["circuits"]) == 2
