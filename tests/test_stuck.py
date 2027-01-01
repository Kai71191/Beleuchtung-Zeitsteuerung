"""Lampen, die beim weichen Schalten bei 1 % hängen bleiben."""
import pytest
from .test_motion import BWM, CT, Rig, rig  # noqa: F401
from .conftest import S

class Stuck:
    """Lampe im Stil vieler Zigbee-Lampen: Aus mit Übergang dimmt nur."""
    def __init__(self, rig, eid="light.m", ignore=0):
        self.h, self.eid, self.ignore, self.calls, self.lose_on = rig.hass, eid, ignore, [], False
        self.h.services.async_register("light", "turn_off", self.off); self.h.services.async_register("light", "turn_on", self.turn)
    def put(self, s, **k): self.h.states.async_set(self.eid, s, dict(self.h.states.get(self.eid).attributes) | k)
    async def off(self, c):
        t = c.data.get("transition"); self.calls.append(("off", t))
        if t: self.put("on", brightness=3)
        elif self.ignore: self.ignore -= 1
        else: self.put("off", brightness=None)
    async def turn(self, c):
        d = c.data; self.calls.append(("on", d.get("brightness_pct"), d.get("transition")))
        if self.lose_on and d.get("transition"): return
        self.put("on", brightness=round(d.get("brightness_pct", 100) * 2.55))
    @property
    def state(self): s = self.h.states.get(self.eid); return s.state, s.attributes.get("brightness")

async def start(rig, **k):
    await rig.start(attrs={"supported_features": 32}, **k); await rig.mo.async_update({"fade": {"enabled": True, "on": 1, "off": 5}})
    return Stuck(rig)

async def test_finished_with_plain_off(rig, env):
    lamp = await start(rig); await rig.move(); await rig.move(False)
    await env.go("2026-12-26T12:03:01"); assert lamp.state == ("on", 3) and lamp.calls[-1] == ("off", 5)
    await env.go("2026-12-26T12:03:09"); assert lamp.state[0] == "off" and lamp.calls[-1] == ("off", None)
    n = len(lamp.calls); await env.go("2026-12-26T12:10:00"); assert len(lamp.calls) == n          # kein Nachfeuern

async def test_retries_and_next_motion_takes_over(rig, env):
    lamp = await start(rig); lamp.ignore = 99; await rig.move(); await rig.move(False)
    for t in ("03:01", "03:09", "03:20", "03:51", "06:00", "08:00"): await env.go("2026-12-26T12:" + t)
    assert lamp.state == ("on", 3) and lamp.calls.count(("off", None)) == 3                         # dann Ruhe
    lamp.ignore = 0; await rig.move(); assert lamp.state[1] > 200                                   # Melder übernimmt wieder
    await rig.move(False); await env.go("2026-12-26T12:12:00"); await env.go("2026-12-26T12:12:10"); assert lamp.state[0] == "off"

@pytest.mark.parametrize("how", ["neu an", "heller"])
async def test_someone_wants_it_on(rig, env, how):
    lamp = await start(rig); await rig.move(); lamp.put("on", brightness=150); await rig.move(False)
    await env.go("2026-12-26T12:03:01"); await env.go("2026-12-26T12:03:02")
    if how == "neu an": lamp.put("off"); lamp.put("on", brightness=100)
    else: lamp.put("on", brightness=255)
    lamp.calls.clear(); await env.go("2026-12-26T12:03:30"); assert lamp.calls == [] and lamp.state[0] == "on"

async def test_motion_during_fade_cancels_check(rig, env):
    lamp = await start(rig); await rig.move(); await rig.move(False); await env.go("2026-12-26T12:03:01")
    await rig.move(); await env.go("2026-12-26T12:03:30"); assert lamp.state[1] > 200 and ("off", None) not in lamp.calls

async def test_fade_in_that_got_lost(rig, env):
    lamp = await start(rig); lamp.lose_on = True; lamp.put("off"); 
    await rig.move(); lamp.put("on", brightness=3); await env.go("2026-12-26T12:00:04"); assert lamp.state[1] == 255 and lamp.calls[-1] == ("on", 100, None)

async def test_schedule_and_reload(rig, env):
    lamp = await start(rig, lamps=("light.x",), circuits=("light.m",)); m = env.m
    await m.async_update_circuit("light.m", {"light": {"brightness": 40, "color": None}}); await m.async_update_group("aussen", {"fade": {"enabled": True, "on": 2, "off": 9}})
    await env.go("2026-12-26T16:10:00"); await env.go("2026-12-26T18:10:00"); assert lamp.state == ("on", 3)
    await env.hass.config_entries.async_unload(env.entry.entry_id); assert lamp.state[0] == "off"     # Neuladen mitten im Dimmen
