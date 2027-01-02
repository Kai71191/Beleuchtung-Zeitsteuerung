"""Dieselben Lampen bei Zeitplan und Bewegungsmelder, direkt oder über Gruppen."""
import pytest
from .test_motion import BWM, CT, Rig, rig  # noqa: F401

class Garden:
    M = ("light.a", "light.b")
    def __init__(self, rig): self.h, self.calls = rig.hass, []
    async def start(self, rig, lamps, circuits, attr="entity_id", **k):
        self.attr = attr; await rig.start(lamps=lamps, circuits=circuits, **k)
        for s in ("turn_on", "turn_off"): self.h.services.async_register("light", s, self.serve)
        for e in self.M: self.h.states.async_set(e, "off", CT)
        self.group(); return self
    def group(self): self.h.states.async_set("light.grp", "on" if self.on else "off", CT | {self.attr: list(self.M)})
    async def serve(self, c):
        e = c.data["entity_id"]; e = e if isinstance(e, str) else e[0]
        self.calls.append((c.service, e, c.data.get("brightness_pct")))
        for x in self.M if e == "light.grp" else (e,): self.h.states.async_set(x, c.service[5:], CT | ({"brightness": c.data.get("brightness", round(c.data.get("brightness_pct", 100) * 2.55))} if c.service == "turn_on" else {}))
        self.group()
    def hand(self, e, s): self.h.states.async_set(e, s, CT); self.group()
    @property
    def on(self): return [e for e in self.M if self.h.states.get(e).state == "on"]

@pytest.mark.parametrize("attr", ["entity_id", "group_entities"])
async def test_group_at_sensor_single_in_schedule(rig, env, attr):
    g = await Garden(rig).start(rig, ("light.grp",), ("light.a",), attr)
    await env.go("2026-12-26T15:53:30"); await rig.move(); assert g.on == list(g.M) and g.calls == [("turn_on", "light.grp", 100)]   # ganze Gruppe, ein Befehl
    await env.go("2026-12-26T16:10:00"); await rig.move(False); await env.go("2026-12-26T16:20:00"); assert g.on == ["light.a"]
    await rig.move(); assert g.on == list(g.M); await rig.move(False); await env.go("2026-12-26T16:30:00"); assert g.on == ["light.a"]
    await env.go("2026-12-26T18:10:00"); assert g.on == []
    g.calls.clear(); await rig.move(); await rig.move(False); await env.go("2026-12-26T18:20:00"); assert g.on == [] and g.calls[-1][:2] == ("turn_off", "light.grp")

async def test_single_at_sensor_group_in_schedule(rig, env):
    g = await Garden(rig).start(rig, ("light.a",), ("light.grp",))
    await env.go("2026-12-26T15:53:30"); await rig.move(); await env.go("2026-12-26T16:10:00"); await rig.move(False); await env.go("2026-12-26T16:20:00"); assert g.on == list(g.M)
    await env.go("2026-12-26T18:08:00"); await rig.move(); await env.go("2026-12-26T18:10:00"); assert g.on == ["light.a"]            # Zeitplan endet, hier ist noch Bewegung
    assert env.m.snapshot()["groups"][0]["circuits"][0]["by_motion"]
    await rig.move(False); await env.go("2026-12-26T18:20:00"); assert g.on == []

async def test_slow_lamp_still_belongs_to_schedule(rig, env):
    """Die Lampe meldet 'an' verspätet, wenn die Bewegung kommt."""
    g = await Garden(rig).start(rig, ("light.a",), ("light.a",)); serve = g.serve
    async def lost(c): g.calls.append(("verspätet",))
    g.h.services.async_register("light", "turn_on", lost); await env.go("2026-12-26T16:10:00"); g.h.services.async_register("light", "turn_on", serve)
    assert g.on == []; await rig.move(); assert g.on == ["light.a"]; await rig.move(False); await env.go("2026-12-26T16:20:00"); assert g.on == ["light.a"]

async def test_switched_off_by_hand_returns_to_off(rig, env):
    g = await Garden(rig).start(rig, ("light.a",), ("light.a",))
    await env.go("2026-12-26T16:10:00"); await env.go("2026-12-26T16:12:00"); g.hand("light.a", "off"); await env.go("2026-12-26T16:13:00")
    await rig.move(); assert g.on == ["light.a"]; await rig.move(False); await env.go("2026-12-26T16:20:00"); assert g.on == []

async def test_adjust_inside_group_returns_to_schedule(rig, env):
    g = await Garden(rig).start(rig, ("light.grp",), ("light.a",), adjust=True)
    await env.m.async_update_circuit("light.a", {"light": {"brightness": 30, "color": None}})
    await env.go("2026-12-26T16:10:00"); await rig.move(); assert g.on == list(g.M) and g.h.states.get("light.a").attributes["brightness"] > 100
    await rig.move(False); await env.go("2026-12-26T16:20:00"); assert g.on == ["light.a"] and g.h.states.get("light.a").attributes["brightness"] == 76

async def test_restart_keeps_scheduled_lamp(rig, env, freezer):
    g = await Garden(rig).start(rig, ("light.grp",), ("light.a",)); await env.go("2026-12-26T16:10:00"); await rig.move(); h, e = rig.hass, env.entry
    await h.config_entries.async_unload(e.entry_id); h.states.async_set(BWM, "off"); freezer.move_to("2026-12-26T16:30:00+01:00")
    await h.config_entries.async_setup(e.entry_id); await h.async_block_till_done(); await env.go("2026-12-26T16:40:00"); assert g.on == ["light.a"]

async def test_expand(rig, env):
    g = await Garden(rig).start(rig, ("light.a",), ("light.b",)); x = env.m.expand; s = g.h.states.async_set
    s("light.outer", "on", {"entity_id": ["light.grp", "light.a", "light.fehlt"]}); s("light.loop", "on", {"entity_id": ["light.loop", "light.a"]}); s("group.mix", "on", {"entity_id": ["light.a", "cover.x"]}); s("cover.x", "open")
    assert x("light.outer") == ["light.a", "light.b"] and x("light.loop") == ["light.a"] and x("group.mix") == ["group.mix"] and x("light.weg") == ["light.weg"]
