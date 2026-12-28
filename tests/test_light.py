from .conftest import A
OFF = {"supported_color_modes": ["color_temp", "hs"], "min_color_temp_kelvin": 2200, "max_color_temp_kelvin": 6500}

def mock(hass):
    calls = []
    async def h(c):
        calls.append((c.service, {k: v for k, v in c.data.items() if k != "entity_id"}))
        ids = c.data["entity_id"]
        for e in [ids] if isinstance(ids, str) else ids:
            old = hass.states.get(e)
            hass.states.async_set(e, "on" if c.service == "turn_on" else "off", old.attributes)
    for s in ("turn_on", "turn_off"): hass.services.async_register("light", s, h)
    return calls

async def test_scheduled_with_brightness_and_color(env):
    hass = env.hass
    hass.states.async_set("light.ct", "off", OFF); hass.states.async_set("light.dim", "off", {"supported_color_modes": ["brightness"]})
    hass.states.async_set("light.plain", "off", {"supported_color_modes": ["onoff"]}); hass.states.async_set("light.last", "off", OFF)
    calls = mock(hass)
    m = await env.start(aussen=["light.ct", "light.dim", "light.plain", "light.last"], saison=[])
    temp = {"brightness": 40, "color": {"type": "temp", "kelvin": 2000}}
    for e in ("light.ct", "light.dim", "light.plain"): await m.async_update_circuit(e, {"light": temp})
    assert calls == []   # ausgeschaltete Lampen bleiben aus
    await env.go("2026-12-26T16:10:00")
    assert calls == [("turn_on", {"brightness_pct": 40, "color_temp_kelvin": 2200}), ("turn_on", {"brightness_pct": 40}), ("turn_on", {}), ("turn_on", {})]
    calls.clear()        # leuchtet: Änderung sofort sichtbar
    await m.async_update_circuit("light.ct", {"light": {"brightness": None, "color": {"type": "rgb", "rgb": [255, 0, 10]}}})
    assert calls == [("turn_on", {"rgb_color": [255, 0, 10]})]
    calls.clear(); await env.go("2026-12-26T18:10:00")
    assert calls == [("turn_off", {})] * 4
    calls.clear(); await m.async_manual("light.dim", True); assert calls == [("turn_on", {"brightness_pct": 40})]

async def test_upgrade_from_1_0(env, hass_storage):
    hass_storage["aussenbeleuchtung"] = {"version": 1, "minor_version": 1, "key": "aussenbeleuchtung", "data": {"groups": {}, "circuits": {A[0]: {"mode": "off", "name": "Hof", "schedule": None}}, "applied": {}, "soc": {}}}
    m = await env.start()
    assert m.circuits[A[0]] == {"mode": "off", "name": "Hof", "schedule": None, "light": {"brightness": None, "color": None}}

async def test_ws(env, hass_ws_client):
    await env.start(); ws = await hass_ws_client(env.hass)
    async def send(**k):
        await ws.send_json_auto_id(k); return (await ws.receive_json())["success"]
    u = dict(type="aussenbeleuchtung/update_circuit", entity_id=A[0])
    assert await send(**u, light={"brightness": 1, "color": {"type": "rgb", "rgb": [1, 2, 3]}})
    assert await send(**u, light={"brightness": None, "color": {"type": "temp", "kelvin": 2700}})
    assert not await send(**u, light={"brightness": 0, "color": None})
    assert not await send(**u, light={"brightness": 5, "color": {"type": "rgb", "rgb": [1, 2]}})
    assert await send(type="aussenbeleuchtung/switch", entity_id=A[0], on=True) and env.on(*A) == [A[0]]
    assert not await send(type="aussenbeleuchtung/switch", entity_id="light.fremd", on=True)
