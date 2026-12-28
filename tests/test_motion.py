from copy import deepcopy
from datetime import time
from types import MappingProxyType
import pytest
from homeassistant.config_entries import ConfigSubentry
from homeassistant.helpers import device_registry as dr, entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry
from custom_components.aussenbeleuchtung.motion import slot_at
from .conftest import A, S, SOC

BWM, LUX = "binary_sensor.bwm", "sensor.lux"
CT = {"supported_color_modes": ["color_temp", "hs"], "min_color_temp_kelvin": 2000, "max_color_temp_kelvin": 6500}

class Rig:
    def __init__(self, env): self.env, self.hass, self.calls = env, env.hass, []
    async def start(self, lamps=("light.m",), circuits=(), lux=LUX, attrs=None, sub_extra=None, **settings):
        h = self.hass
        async def serve(c):
            eid = c.data["entity_id"]; eid = eid if isinstance(eid, str) else eid[0]
            data = {k: v for k, v in c.data.items() if k != "entity_id"}
            self.calls.append((c.service, eid, data))
            attrs = dict(h.states.get(eid).attributes)
            if c.service == "turn_on":
                if "brightness_pct" in data: attrs["brightness"] = round(data["brightness_pct"] * 2.55)
                if "brightness" in data: attrs["brightness"] = data["brightness"]
                if "color_temp_kelvin" in data: attrs |= {"color_temp_kelvin": data["color_temp_kelvin"], "color_mode": "color_temp"}
            h.states.async_set(eid, c.service[5:], attrs)
        for s in ("turn_on", "turn_off"): h.services.async_register("light", s, serve)
        for e in {*lamps, *circuits}: h.states.async_set(e, "off", CT | (attrs or {}))
        h.states.async_set(BWM, "off"); h.states.async_set(LUX, "5")
        sub = ConfigSubentry(subentry_id="z1", subentry_type="motion", title="Hof", unique_id=None,
            data=MappingProxyType({"motion": BWM, "lamps": list(lamps), **({"lux": lux} if lux else {}), **(sub_extra or {})}))
        e = self.env.entry = MockConfigEntry(domain="aussenbeleuchtung", title="x",
            options={"aussen": list(circuits) or [A[0]], "saison": [], "soc_entity": SOC},
            subentries_data=[sub.as_dict() | {"data": dict(sub.data)}])
        e.add_to_hass(h)
        assert await h.config_entries.async_setup(e.entry_id); await h.async_block_till_done()
        if "delay" in settings:
            slots = deepcopy(self.mo.zones["z1"].settings["slots"]); d = settings.pop("delay")
            for v in slots.values(): v["delay"] = d
            settings["slots"] = slots
        if settings: await self.mo.async_update_zone("z1", settings)
        self.calls.clear(); return self
    @property
    def mo(self): return self.env.m.motion
    async def set(self, eid, state): self.hass.states.async_set(eid, state); await self.hass.async_block_till_done()
    async def move(self, on=True): await self.set(BWM, "on" if on else "off")
    def on(self, e="light.m"): return self.hass.states.get(e).state == "on"
    def take(self): c = list(self.calls); self.calls.clear(); return c

@pytest.fixture
def rig(env): return Rig(env)

def test_slots():
    s = {"early": "06:00", "noon": "11:00", "evening": "17:00", "night": "22:00"}
    assert [slot_at(s, time(*t)) for t in ((3, 0), (6, 0), (12, 0), (21, 59), (22, 0))] == ["night", "early", "noon", "evening", "night"]
    assert slot_at(s | {"night": "00:30"}, time(0, 10)) == "evening"

async def test_light_per_daytime_and_delay(rig, env):
    await rig.start()                                      # 12:00 Mittag
    await rig.move(); assert rig.take() == [("turn_on", "light.m", {"brightness_pct": 100, "color_temp_kelvin": 4000})]
    await rig.move(False); assert rig.on()                 # Leuchtdauer 3 min ab 12:00
    await env.go("2026-12-26T12:02:55"); assert rig.on()
    await env.go("2026-12-26T12:03:01"); assert not rig.on()
    # neue Erkennung startet die Zeit neu
    await env.go("2026-12-26T12:10:00"); await rig.move(); await rig.move(False)
    await env.go("2026-12-26T12:12:00"); await rig.move(); await rig.move(False)
    await env.go("2026-12-26T12:14:00"); assert rig.on()
    await env.go("2026-12-26T12:15:01"); assert not rig.on()
    # Zeit abgelaufen, Bewegung noch erkannt: an lassen, dann sofort aus
    await rig.move(); await env.go("2026-12-26T12:25:00"); assert rig.on()
    await rig.move(False); assert not rig.on()
    await env.go("2026-12-26T23:00:00"); rig.take()
    await rig.move(); assert rig.take() == [("turn_on", "light.m", {"brightness_pct": 20, "color_temp_kelvin": 2200})]

async def test_lux(rig, env):
    await rig.start(lux_max=20)
    await rig.set(LUX, "20"); await rig.move(); assert not rig.on()
    await rig.set(LUX, "19"); assert rig.on()              # wird während der Bewegung dunkel
    await rig.set(LUX, "400"); assert rig.on()             # eigenes Licht schaltet nicht aus
    await rig.move(False); await env.go("2026-12-26T12:05:00"); assert not rig.on()
    await rig.move(); assert rig.on()                      # 400 lx stammt noch vom eigenen Licht
    await rig.move(False); await env.go("2026-12-26T12:10:00")
    await rig.set(LUX, "401"); await rig.move(); assert not rig.on()
    await rig.move(False); await rig.set(LUX, "unavailable"); await rig.move(); assert rig.on()

async def test_slot_without_light_and_off_modes(rig, env):
    await rig.start()
    slots = deepcopy(rig.mo.zones["z1"].settings["slots"]); slots["noon"]["enabled"] = False
    await rig.mo.async_update_zone("z1", {"slots": slots})
    await rig.move(); assert not rig.on()
    slots["noon"]["enabled"] = True; await rig.mo.async_update_zone("z1", {"slots": slots}); assert rig.on()
    slots["noon"]["light"]["brightness"] = 33; rig.take()
    await rig.mo.async_update_zone("z1", {"slots": slots}); assert rig.take()[0][2]["brightness_pct"] == 33
    await rig.mo.async_update({"mode": "off"}); assert not rig.on()
    await rig.move(False); await rig.move(); assert not rig.on()
    await rig.mo.async_update({"mode": "auto"}); assert rig.on()
    await rig.hass.services.async_call("switch", "turn_off", {"entity_id": "switch.hof_licht_bei_bewegung"}, blocking=True)
    assert not rig.on()

async def test_lit_lamps_untouched_or_restored(rig, env):
    await rig.start(lamps=("light.m", "light.n"))
    rig.hass.states.async_set("light.n", "on", CT | {"brightness": 60, "color_mode": "color_temp", "color_temp_kelvin": 2700})
    await rig.move(); assert [c[1] for c in rig.take()] == ["light.m"]
    await rig.move(False); await env.go("2026-12-26T12:05:00"); assert rig.on("light.n") and not rig.on(); rig.take()
    await rig.mo.async_update_zone("z1", {"adjust": True})
    await rig.move(); assert len(rig.take()) == 2
    await rig.move(False); await env.go("2026-12-26T12:10:00")
    assert sorted(rig.take()) == [("turn_off", "light.m", {}), ("turn_on", "light.n", {"brightness": 60, "color_temp_kelvin": 2700})]
    await rig.move(); await rig.set("light.n", "off"); await rig.move(False); await env.go("2026-12-26T12:15:00")
    assert not rig.on("light.n")                          # inzwischen von Hand aus: bleibt aus

async def test_with_schedule(rig, env):
    await rig.start(circuits=("light.m",), delay=5)
    # Zeitplan übernimmt während der Bewegung: bleibt danach an
    await env.go("2026-12-26T15:50:00"); await rig.move(); assert rig.on()
    await env.go("2026-12-26T16:10:00"); await rig.move(False); await env.go("2026-12-26T16:20:00"); assert rig.on()
    # Zeitplan endet während der Bewegung: Licht bleibt bis zum Nachlauf
    await env.go("2026-12-26T17:50:00"); await rig.move(); await env.go("2026-12-26T18:10:00"); assert rig.on()
    assert rig.env.m.snapshot()["groups"][0]["circuits"][0]["by_motion"]
    await rig.move(False); assert not rig.on()            # Leuchtdauer war schon um
    # Betriebsart Aus gewinnt sofort
    await rig.move(); assert rig.on()
    await env.m.async_update_group("aussen", {"mode": "off"}); assert not rig.on()

async def test_adjust_with_schedule(rig, env):
    await rig.start(circuits=("light.m",), adjust=True)
    await env.m.async_update_circuit("light.m", {"light": {"brightness": 30, "color": None}})
    await env.go("2026-12-26T15:50:00"); await rig.move(); rig.take()
    await env.go("2026-12-26T16:10:00"); assert rig.take() == []
    await rig.move(False); await env.go("2026-12-26T16:15:00"); assert rig.take() == [("turn_on", "light.m", {"brightness_pct": 30})]

async def test_manual_in_view_wins(rig, env):
    await rig.start(circuits=("light.m",))
    await rig.move(); await env.m.async_manual("light.m", False); assert not rig.on()
    await env.m.async_manual("light.m", True)
    await rig.move(False); await env.go("2026-12-26T12:10:00"); assert rig.on()

async def test_restart_while_lit(rig, env, freezer):
    await rig.start(); await rig.move(); assert rig.on()
    h, e = rig.hass, env.entry
    await h.config_entries.async_unload(e.entry_id)
    h.states.async_set(BWM, "off"); freezer.move_to("2026-12-26T12:30:00+01:00")
    await h.config_entries.async_setup(e.entry_id); await h.async_block_till_done()
    assert rig.on(); await env.go("2026-12-26T12:33:30"); assert not rig.on()
    # Melder gelöscht, während er Licht hält
    await rig.move(); assert rig.on()
    h.config_entries.async_remove_subentry(e, "z1"); await h.async_block_till_done()
    assert not rig.on() and not rig.mo.zones

async def test_flow(env):
    h = env.hass; await env.start(); e = env.entry
    dev = dr.async_get(h).async_get_or_create(config_entry_id=e.entry_id, identifiers={("x", "1")})
    reg = er.async_get(h)
    def add(dom, name, **k): return reg.async_get_or_create(dom, "hue", name, suggested_object_id=name, device_id=dev.id, **k).entity_id
    m = add("binary_sensor", "flur_bewegung", original_device_class="motion")
    add("sensor", "flur_lux", original_device_class="illuminance"); add("sensor", "flur_batt", original_device_class="battery"); add("select", "flur_motion_sensitivity")
    sf = h.config_entries.subentries
    r = await sf.async_init((e.entry_id, "motion"), context={"source": "user"})
    r = await sf.async_configure(r["flow_id"], {"name": "Flur", "motion": m, "lamps": []}); assert r["errors"]
    r = await sf.async_configure(r["flow_id"], {"name": "Flur", "motion": m, "lamps": [A[0], A[1]]})
    sug = {str(k): (k.description or {}).get("suggested_value") for k in r["data_schema"].schema}
    assert sug.pop("blocker") is None
    assert sug == {"lux": "sensor.flur_lux", "battery": "sensor.flur_batt", "sensitivity": "select.flur_motion_sensitivity"}
    r = await sf.async_configure(r["flow_id"], sug); assert r["type"] == "create_entry"
    await h.async_block_till_done()
    z = next(iter(env.m.motion.zones.values())); assert z.lamps == [A[0], A[1]] and z.lux == "sensor.flur_lux"
    assert h.states.get("switch.flur_licht_bei_bewegung").state == "on" and h.states.get("select.bewegungsmelder_betriebsart").state == "auto"
    await env.m.motion.async_update_zone(z.id, {"lux_max": 9})
    r = await sf.async_init((e.entry_id, "motion"), context={"source": "reconfigure", "subentry_id": z.id})
    r = await sf.async_configure(r["flow_id"], {"name": "Diele", "motion": m, "lamps": [A[2]]})
    r = await sf.async_configure(r["flow_id"], {"lux": "sensor.flur_lux"}); assert r["type"] == "abort"
    await h.async_block_till_done()
    n = env.m.motion.zones[z.id]; assert (n.name, n.lamps, n.battery, n.settings["lux_max"]) == ("Diele", [A[2]], None, 9)
    reg.async_update_entity(m, new_entity_id="binary_sensor.neu"); await h.async_block_till_done()
    assert env.m.motion.zones[z.id].motions == ["binary_sensor.neu"]

async def test_ws(rig, hass_ws_client):
    await rig.start(); ws = await hass_ws_client(rig.hass)
    async def send(**k): await ws.send_json_auto_id(k); return (await ws.receive_json())["success"]
    U = "aussenbeleuchtung/update_"
    st = {"early": "05:30", "noon": "10:00", "evening": "18:00", "night": "23:00"}
    assert await send(type=U + "motion", starts=st, mode="auto") and await send(type=U + "zone", zone="z1", starts=st, slots={k: v | {"delay": 0} for k, v in rig.mo.zones["z1"].settings["slots"].items()})
    assert await send(type=U + "zone", zone="z1", starts=None)
    assert not await send(type=U + "zone", zone="weg", adjust=True) and not await send(type=U + "motion", starts={"early": "05:30"})
    await rig.move(); assert rig.on(); await rig.move(False); assert not rig.on()

async def test_time_per_slot(rig, env):
    await rig.start()
    slots = deepcopy(rig.mo.zones["z1"].settings["slots"]); slots["noon"]["delay"] = 1; slots["night"]["delay"] = 10
    await rig.mo.async_update_zone("z1", {"slots": slots})
    await rig.move(); await rig.move(False); await env.go("2026-12-26T12:01:01"); assert not rig.on()
    await env.go("2026-12-26T23:00:00"); await rig.move(); await rig.move(False)
    await env.go("2026-12-26T23:09:00"); assert rig.on()
    await env.go("2026-12-26T23:10:01"); assert not rig.on()

async def test_without_lux_sensor(rig, env):
    await rig.start(lux=None); await rig.set(LUX, "9999")
    await rig.move(); assert rig.on()

async def test_upgrade_from_1_3(rig, env, hass_storage):
    from custom_components.aussenbeleuchtung.const import default_zone
    z = default_zone()
    for v in z["slots"].values(): del v["delay"]
    z["delay"] = 7
    hass_storage["aussenbeleuchtung"] = {"version": 1, "minor_version": 1, "key": "aussenbeleuchtung", "data": {"motion": {"zones": {"z1": z}}}}
    await rig.start(); s = rig.mo.zones["z1"].settings
    assert "delay" not in s and {v["delay"] for v in s["slots"].values()} == {7}

async def test_last_motion(rig, env, freezer):
    await rig.start(); h, e = rig.hass, env.entry
    last = lambda: rig.env.m.snapshot()["motion"]["zones"][0]["last_motion"]
    assert last() is None
    await rig.move(); await env.go("2026-12-26T12:05:00"); await rig.move(False)
    assert last() == "2026-12-26T11:00:00+00:00"            # Zeitpunkt der Erkennung
    await rig.set(LUX, "9000"); await env.go("2026-12-26T13:00:00"); await rig.move(); await rig.move(False)
    assert not rig.on() and last() == "2026-12-26T12:00:00+00:00"   # auch bei Helligkeit
    await h.config_entries.async_unload(e.entry_id); freezer.move_to("2026-12-26T15:00:00+01:00")
    await h.config_entries.async_setup(e.entry_id); await h.async_block_till_done()
    assert last() == "2026-12-26T12:00:00+00:00"
