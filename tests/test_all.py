import pytest
from homeassistant.exceptions import HomeAssistantError
from .conftest import A, S
ALL = "switch.lampen_zeit_alle_lampen"

async def test_master_switch(env):
    h = env.hass; m = await env.start()
    async def sw(s):
        await h.services.async_call("switch", s, {"entity_id": ALL}, blocking=True); await h.async_block_till_done()
    assert h.states.get(ALL).state == "off"
    await sw("turn_on"); assert env.on(*A, *S) == A and h.states.get(ALL).state == "on"
    await env.manual(A[0], False); assert h.states.get(ALL).state == "on"
    await sw("toggle"); assert env.on(*A) == [] and h.states.get(ALL).state == "off"
    # Zeitplan bleibt aktiv und übernimmt am nächsten Schaltpunkt
    await env.go("2026-12-26T16:10:00"); assert env.on(*A, *S) == A + S
    await sw("turn_off"); await m.async_evaluate(); assert env.on(*A, *S) == S
    await env.go("2026-12-26T18:10:00"); await env.go("2026-12-27T06:00:01"); assert env.on(*A) == A

async def test_ws_group(env, hass_ws_client):
    h = env.hass; m = await env.start()
    await m.async_manual_group("aussen", True); await m.async_manual_group("saison", True)
    ws = await hass_ws_client(h)
    await ws.send_json_auto_id({"type": "aussenbeleuchtung/switch_group", "group": "saison", "on": False})
    assert (await ws.receive_json())["success"] and env.on(*A, *S) == A

async def test_partial_failure_and_unavailable(env):
    h = env.hass
    h.states.async_set("switch.weg", "unavailable"); h.states.async_set("switch.kaputt", "off")
    m = await env.start(aussen=["switch.weg", "switch.kaputt", A[0]], saison=[])
    seen = []
    async def bad(c): seen.append(c.data["entity_id"]); raise RuntimeError("x")
    h.services.async_register("switch", "turn_on", bad)
    with pytest.raises(HomeAssistantError, match="switch.kaputt"): await m.async_manual_group("aussen", True)
    assert env.on(A[0]) == [A[0]] and len(seen) == 1

async def test_lit_lamps_keep_their_light(env):
    h = env.hass; at = {"supported_color_modes": ["brightness"]}
    h.states.async_set("light.a", "on", at); h.states.async_set("light.b", "off", at)
    m = await env.start(aussen=["light.a", "light.b"], saison=[])
    await m.async_update_circuit("light.b", {"light": {"brightness": 40, "color": None}})
    calls = []
    async def ok(c): calls.append(dict(c.data))
    h.services.async_register("light", "turn_on", ok)
    await m.async_manual_group("aussen", True)
    assert calls == [{"entity_id": "light.b", "brightness_pct": 40}]
