"""Schreibvorgänge: nur bei echten Änderungen, Laufzeitdaten gebündelt."""
from datetime import timedelta
from unittest.mock import patch
import pytest
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed
from .conftest import A, SOC
from .test_motion import LUX, Rig, rig  # noqa: F401

@pytest.fixture
def writes():
    real = Store._async_write_data; log = []
    async def spy(self, *a, **k):
        if self.key == "aussenbeleuchtung": log.append(1)
        return await real(self, *a, **k)
    with patch.object(Store, "_async_write_data", spy): yield log

async def wait(h, freezer, s):
    freezer.tick(timedelta(seconds=s)); async_fire_time_changed(h, dt_util.utcnow()); await h.async_block_till_done(wait_background_tasks=True)

async def test_battery_updates_write_nothing(rig, writes, freezer):
    await rig.start(); await wait(rig.hass, freezer, 400); writes.clear()
    for i in range(50): await rig.set(SOC, str(20 + i)); await rig.set(LUX, str(i)); await wait(rig.hass, freezer, 20)
    assert writes == []

async def test_motion_is_bundled(rig, writes, freezer):
    await rig.start(); await wait(rig.hass, freezer, 400); writes.clear()
    for _ in range(30): await rig.move(); await wait(rig.hass, freezer, 5); await rig.move(False); await wait(rig.hass, freezer, 5)
    assert 0 < len(writes) <= 2          # 30 Bewegungen in 5 Minuten

async def test_settings_are_saved_at_once(rig, env, writes, freezer, hass_storage):
    await rig.start(); await wait(rig.hass, freezer, 400); writes.clear()
    await rig.move(); await rig.mo.async_update({"permanent_hours": 7}); await wait(rig.hass, freezer, 3)
    assert len(writes) == 1
    d = hass_storage["aussenbeleuchtung"]["data"]["motion"]; assert d["config"]["permanent_hours"] == 7 and "z1" in d["last_motion"]
    await env.hass.config_entries.async_unload(env.entry.entry_id); assert len(writes) == 1   # nichts Neues

async def test_unload_keeps_runtime_state(rig, env, freezer, hass_storage):
    await rig.start(); await rig.move(); await env.hass.config_entries.async_unload(env.entry.entry_id)
    assert hass_storage["aussenbeleuchtung"]["data"]["motion"]["held"]["light.m"]["zones"] == ["z1"]

async def test_unreachable_lamp_does_not_write(env, writes, freezer):
    env.hass.states.async_set("switch.weg", "unavailable")
    await env.start(aussen=["switch.weg"], saison=[]); await env.go("2026-12-26T16:10:00"); await wait(env.hass, freezer, 400); writes.clear()
    for _ in range(20): await wait(env.hass, freezer, 61)
    assert writes == []
