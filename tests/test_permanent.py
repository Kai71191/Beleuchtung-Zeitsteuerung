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
    await rig.mo.async_update({"permanent_hours": 0})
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

async def test_ends_after_three_hours(rig, env, freezer):
    await rig.start(); await sw(rig, "turn_on")
    assert rig.mo.snapshot()["zones"][0]["permanent_until"] == "2026-12-26T14:00:00+00:00"
    await env.go("2026-12-26T14:59:50"); assert rig.on()
    await env.go("2026-12-26T15:00:01"); assert not rig.on() and rig.hass.states.get(SW).state == "off"
    await sw(rig, "turn_on"); await sw(rig, "turn_off"); await sw(rig, "turn_on")          # Zeit beginnt neu
    await env.go("2026-12-26T17:59:00"); assert rig.on(); await env.go("2026-12-26T18:00:05"); assert not rig.on()

async def test_end_with_motion_continues_normally(rig, env):
    await rig.start(); await sw(rig, "turn_on"); await env.go("2026-12-26T14:58:00"); await rig.move()
    await env.go("2026-12-26T15:00:01"); assert rig.on() and rig.hass.states.get(SW).state == "off"
    await rig.move(False); await env.go("2026-12-26T15:03:05"); assert not rig.on()

async def test_restart_does_not_extend(rig, env, freezer):
    await rig.start(); await sw(rig, "turn_on"); h, e = rig.hass, env.entry
    async def restart(t):
        await h.config_entries.async_unload(e.entry_id); freezer.move_to(f"2026-12-26T{t}+01:00")
        await h.config_entries.async_setup(e.entry_id); await h.async_block_till_done()
    await restart("14:00:00"); assert rig.on()
    await restart("16:00:00"); await env.go("2026-12-26T16:00:02"); assert not rig.on()   # Ende lag in der Auszeit

async def test_hours_adjustable_and_zero(rig, env):
    await rig.start(); await sw(rig, "turn_on"); await rig.mo.async_update({"permanent_hours": 0})
    await env.go("2026-12-26T17:00:00"); assert rig.on() and rig.mo.snapshot()["zones"][0]["permanent_until"] is None
    await rig.mo.async_update({"permanent_hours": 6}); await env.go("2026-12-26T17:59:00"); assert rig.on()
    await env.go("2026-12-26T18:00:01"); assert not rig.on()

async def test_already_on_from_1_8(rig, env, hass_storage):
    from custom_components.aussenbeleuchtung.const import default_zone
    z = default_zone() | {"permanent": True}; del z["permanent_since"]
    hass_storage["aussenbeleuchtung"] = {"version": 1, "minor_version": 1, "key": "aussenbeleuchtung", "data": {"motion": {"zones": {"z1": z}, "held": {"light.m": {"prev": None, "zones": ["z1"]}}}}}
    await rig.start(); rig.hass.states.async_set("light.m", "on", CT)
    await env.go("2026-12-26T14:59:00"); assert rig.on(); await env.go("2026-12-26T15:00:01"); assert not rig.on()
