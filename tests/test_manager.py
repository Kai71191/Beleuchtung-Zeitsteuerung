from copy import deepcopy
import json
from homeassistant.core import CoreState
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from .conftest import A, S, SOC

async def test_evening_all_and_defaults(env):
    await env.start()
    assert env.on(*A, *S) == []
    await env.go("2026-12-26T15:40:00"); assert env.on(*A) == []
    await env.go("2026-12-26T16:10:00"); assert env.on(*A, *S) == A + S
    await env.go("2026-12-26T18:10:00"); assert env.on(*A, *S) == []
    await env.go("2026-12-27T06:00:01"); assert env.on(*A, *S) == A + S
    await env.go("2026-12-27T08:30:00"); assert env.on(*A, *S) == []

async def test_own_times_do_not_touch_others(env):
    m = await env.start()
    await m.async_update_circuit(A[1], {"mode": "own"})
    own = deepcopy(m.circuits[A[1]]["schedule"])
    own["evening"]["on"] = {"type": "time", "time": "20:00", "offset": 0}
    own["evening"]["off"] = {"type": "time", "time": "23:00", "offset": 0}
    await m.async_update_circuit(A[1], {"schedule": own})
    assert m.groups["aussen"]["schedule"]["evening"]["on"]["type"] == "sunset"
    await env.go("2026-12-26T16:10:00"); assert env.on(*A) == [A[0], *A[2:]]
    await env.go("2026-12-26T20:00:01"); assert env.on(*A) == [A[1]]
    await env.go("2026-12-26T23:00:01"); assert env.on(*A) == []

async def test_manual_is_respected_until_next_point(env):
    m = await env.start()
    await env.go("2026-12-26T16:10:00")
    await env.manual(A[0], False)
    env.hass.states.async_set(SOC, "50"); await env.hass.async_block_till_done()
    await m.async_evaluate(); assert A[0] not in env.on(*A)
    await env.go("2026-12-26T18:10:00"); await env.manual(A[0], True)
    await env.go("2026-12-27T00:00:01"); assert env.on(*A) == [A[0]]
    await env.go("2026-12-27T06:00:01"); await env.go("2026-12-27T08:30:00"); assert env.on(*A) == []

async def test_mode_off_and_back(env):
    m = await env.start()
    await env.go("2026-12-26T16:10:00")
    await env.hass.services.async_call("select", "select_option", {"entity_id": "select.saisonbeleuchtung_betriebsart", "option": "off"}, blocking=True)
    await env.hass.async_block_till_done()
    assert env.on(*A, *S) == A
    await m.async_update_group("saison", {"mode": "auto"}); assert env.on(*S) == S
    # Einzelner Kreis aus, auch wenn er von Hand an ist
    await env.go("2026-12-26T18:10:00"); await env.manual(A[0], True)
    await m.async_update_circuit(A[0], {"mode": "off"}); assert env.on(*A) == []
    await env.go("2026-12-27T06:01:00"); assert env.on(*A) == A[1:]

async def test_soc_low_keeps_morning_dark(env):
    m = await env.start()
    await env.go("2026-12-26T19:00:00")
    env.hass.states.async_set(SOC, "29.9")
    await env.go("2026-12-27T06:00:01"); assert env.on(*A) == [] and env.on(*S) == S
    snap = m.snapshot()["groups"][0]["circuits"][0]
    assert snap["soc_blocked"] and snap["windows"][0]["blocked"]
    env.hass.states.async_set(SOC, "60"); await env.hass.async_block_till_done()
    assert env.on(*A) == []            # Entscheidung steht für diesen Morgen
    await env.go("2026-12-27T16:10:00"); assert env.on(*A) == A   # abends ohne Akku-Bedingung
    await env.go("2026-12-27T19:00:00")
    env.hass.states.async_set(SOC, "30")
    await env.go("2026-12-28T06:00:01"); assert env.on(*A) == A    # genau 30 ist nicht unterschritten
    env.hass.states.async_set(SOC, "10"); await env.hass.async_block_till_done()
    assert env.on(*A) == A

async def test_soc_unavailable_then_known(env):
    await env.start()
    await env.go("2026-12-26T19:00:00")
    env.hass.states.async_set(SOC, "unavailable")
    await env.go("2026-12-27T06:00:01"); assert env.on(*A) == A
    env.hass.states.async_set(SOC, "12"); await env.hass.async_block_till_done()
    assert env.on(*A) == []

async def test_missed_point_after_restart(env, freezer):
    await env.start()
    await env.go("2026-12-26T16:10:00"); assert env.on(*A) == A
    assert await env.hass.config_entries.async_unload(env.entry.entry_id)
    freezer.move_to("2026-12-26T21:00:00+01:00")
    assert await env.hass.config_entries.async_setup(env.entry.entry_id)
    await env.hass.async_block_till_done()
    assert env.on(*A, *S) == []

async def test_unavailable_is_caught_up(env):
    await env.start(aussen=["switch.shelly"], saison=[])
    calls = []
    async def h(c): calls.append(c.service)
    env.hass.states.async_set("switch.shelly", "unavailable")
    env.hass.services.async_register("switch", "turn_on", h)
    env.hass.services.async_register("switch", "turn_off", h)
    await env.go("2026-12-26T16:10:00"); assert calls == []
    assert env.m.snapshot()["groups"][0]["circuits"][0]["pending"]
    env.hass.states.async_set("switch.shelly", "off"); await env.hass.async_block_till_done()
    assert calls == ["turn_on"]

async def test_failing_call_does_not_stop_others(env):
    await env.start(aussen=["switch.kaputt", A[0]], saison=[])
    env.hass.states.async_set("switch.kaputt", "off")
    n = []
    async def h(c):
        n.append(1)
        if len(n) < 2: raise RuntimeError("Funk weg")
    env.hass.services.async_register("switch", "turn_on", h)
    await env.go("2026-12-26T16:10:00"); assert env.on(A[0]) == [A[0]] and len(n) == 1
    await env.go("2026-12-26T16:11:30"); assert len(n) == 2
    await env.go("2026-12-26T16:13:30"); assert len(n) == 2

async def test_rename_keeps_times(env):
    er.async_get(env.hass).async_get_or_create("switch", "t", "1", suggested_object_id="alt")
    env.hass.states.async_set("switch.alt", "off")
    m = await env.start(aussen=["switch.alt"], saison=S)
    await m.async_update_circuit("switch.alt", {"mode": "own", "name": "Einfahrt"})
    er.async_get(env.hass).async_update_entity("switch.alt", new_entity_id="switch.neu")
    await env.hass.async_block_till_done()
    assert env.entry.options["aussen"] == ["switch.neu"]
    assert env.m.circuits["switch.neu"]["name"] == "Einfahrt" and env.m.circuits["switch.neu"]["mode"] == "own"

async def test_flow_and_options(env):
    h = env.hass
    r = await h.config_entries.flow.async_init("aussenbeleuchtung", context={"source": "user"})
    r = await h.config_entries.flow.async_configure(r["flow_id"], {"aussen": [], "saison": []})
    assert r["errors"] == {"base": "no_lights"}
    r = await h.config_entries.flow.async_configure(r["flow_id"], {"aussen": A, "saison": [A[0]]})
    assert r["errors"] == {"base": "duplicate"}
    r = await h.config_entries.flow.async_configure(r["flow_id"], {"aussen": A[:3], "saison": S})
    assert r["type"] == "create_entry"
    await h.async_block_till_done()
    e = r["result"]
    await e.runtime_data.async_update_circuit(A[0], {"mode": "off"})
    r = await h.config_entries.options.async_init(e.entry_id)
    r = await h.config_entries.options.async_configure(r["flow_id"], {"aussen": A, "saison": S, "soc_entity": SOC})
    await h.async_block_till_done()
    m = e.runtime_data
    assert m.members["aussen"] == A and m.circuits[A[0]]["mode"] == "off" and m.soc_entity == SOC
    assert await h.config_entries.async_remove(e.entry_id)

async def test_websocket(env, hass_ws_client):
    await env.start()
    ws = await hass_ws_client(env.hass)
    await ws.send_json_auto_id({"type": "aussenbeleuchtung/subscribe"})
    assert (await ws.receive_json())["success"]
    snap = (await ws.receive_json())["event"]
    assert [len(g["circuits"]) for g in snap["groups"]] == [5, 7]
    sched = snap["groups"][0]["schedule"]; sched["evening"]["on"]["time"] = "25:00"
    await ws.send_json_auto_id({"type": "aussenbeleuchtung/update_group", "group": "aussen", "schedule": sched})
    assert not (await ws.receive_json())["success"]
    await ws.send_json_auto_id({"type": "aussenbeleuchtung/update_circuit", "entity_id": A[0], "mode": "own", "name": " Hof "})
    ev = await ws.receive_json(); assert ev["event"]["groups"][0]["circuits"][0]["name"] == "Hof"
    assert (await ws.receive_json())["success"]
    await ws.send_json_auto_id({"type": "aussenbeleuchtung/update_circuit", "entity_id": "light.x", "mode": "own"})
    assert not (await ws.receive_json())["success"]

async def test_next_sensor(env):
    await env.start()
    s = [x for x in env.hass.states.async_all("sensor") if x.entity_id.startswith("sensor.lampen_zeit")]
    assert s[0].state.startswith("2026-12-26T14:5") and s[0].attributes["schaltet_ein"] == A

async def test_new_name_keeps_custom_title(env):
    await env.start(); h = env.hass
    async def restart(title):
        await h.config_entries.async_unload(env.entry.entry_id)
        h.config_entries.async_update_entry(env.entry, title=title)
        await h.config_entries.async_setup(env.entry.entry_id); await h.async_block_till_done()
        return env.entry.title
    assert await restart("Außenbeleuchtung") == "Beleuchtung Zeitsteuerung"
    assert await restart("Mein Licht") == "Mein Licht"
