"""Dauerlicht: Lampen bleiben an, Bewegung wird ignoriert."""
import pytest
from homeassistant.exceptions import HomeAssistantError
from .test_motion import BWM, LUX, CT, Rig, rig  # noqa: F401

SW = "switch.hof_dauerlicht"
async def sw(rig, s):
    await rig.hass.services.async_call("switch", s, {"entity_id": SW}, blocking=True); await rig.hass.async_block_till_done()

async def test_ignores_motion_lux_and_time(rig, env):
    await rig.start(); assert rig.hass.states.get(SW).state == "off"
    await rig.set(LUX, "9000"); await sw(rig, "turn_on")
    assert rig.take() == [("turn_on", "light.m", {"brightness_pct": 100, "color_temp_kelvin": 4000})]
    await rig.move(); await rig.move(False); await env.go("2026-12-26T12:30:00"); await rig.move(); await rig.move(False)
    assert rig.on() and rig.take() == [] and rig.mo.zones["z1"].last_motion.startswith("2026-12-26T11:30")
    await sw(rig, "turn_off"); assert not rig.on()
    await rig.set(LUX, "5"); await rig.move(); assert rig.on()              # danach wieder normal

async def test_switch_on_during_motion_and_off_while_moving(rig, env):
    await rig.start(); await rig.move(); await sw(rig, "turn_on")
    await env.go("2026-12-26T12:10:00"); await rig.move(False); await env.go("2026-12-26T12:20:00"); assert rig.on()
    await rig.move(); rig.take(); await sw(rig, "turn_off"); assert rig.on() and rig.take() == []
    await rig.move(False); await env.go("2026-12-26T12:23:01"); assert not rig.on()

async def test_with_schedule(rig, env):
    await rig.start(circuits=("light.m",)); await env.m.async_update_circuit("light.m", {"light": {"brightness": 30, "color": None}})
    await sw(rig, "turn_on"); rig.take()
    await env.go("2026-12-26T16:10:00"); assert rig.take() == [] and env.m.snapshot()["groups"][0]["circuits"][0]["permanent"]
    await sw(rig, "turn_off"); assert rig.on() and rig.take() == [("turn_on", "light.m", {"brightness_pct": 30})]
    await sw(rig, "turn_on"); await env.go("2026-12-26T18:10:00"); assert rig.on()   # Zeitplan endet, Dauerlicht bleibt
    await sw(rig, "turn_off"); assert not rig.on()

async def test_restart_keeps_it(rig, env, freezer):
    await rig.start(); await sw(rig, "turn_on"); h, e = rig.hass, env.entry
    await h.config_entries.async_unload(e.entry_id); freezer.move_to("2026-12-26T13:00:00+01:00")
    await h.config_entries.async_setup(e.entry_id); await h.async_block_till_done()
    await rig.move(); await rig.move(False); await env.go("2026-12-26T13:30:00"); assert rig.on() and h.states.get(SW).state == "on"
    await sw(rig, "turn_off"); assert not rig.on()

async def test_turning_sensor_or_mode_off_ends_it(rig, env):
    await rig.start(); await sw(rig, "turn_on")
    await rig.mo.async_update({"mode": "off"}); assert not rig.on() and rig.hass.states.get(SW).state == "off"
    with pytest.raises(HomeAssistantError, match="ausgeschaltet"): await rig.mo.async_update_zone("z1", {"permanent": True})
    await rig.mo.async_update({"mode": "auto"}); assert not rig.on()
    await sw(rig, "turn_on"); await rig.mo.async_update_zone("z1", {"enabled": False}); assert not rig.on()

async def test_lit_lamp_returns_and_manual_off(rig, env):
    await rig.start(); rig.hass.states.async_set("light.m", "on", CT | {"brightness": 60, "color_mode": "color_temp", "color_temp_kelvin": 2700})
    await sw(rig, "turn_on"); rig.take(); await sw(rig, "turn_off")
    assert rig.take() == [("turn_on", "light.m", {"brightness": 60, "color_temp_kelvin": 2700})]
    await sw(rig, "turn_on"); await rig.set("light.m", "off"); await rig.move(); assert not rig.on()
    await sw(rig, "turn_off"); assert not rig.on() or rig.mo.zones["z1"].active
