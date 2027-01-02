"""Lampen und Bewegungsmelder aus der Ansicht heraus verwalten."""
from homeassistant.helpers import device_registry as dr, entity_registry as er
from .conftest import A, S, SOC
P = "aussenbeleuchtung/"

async def client(env, hass_ws_client, token=None):
    ws = await hass_ws_client(env.hass, token) if token else await hass_ws_client(env.hass)
    async def send(cmd, **k):
        await ws.send_json_auto_id({"type": P + cmd, **k}); r = await ws.receive_json(); await env.hass.async_block_till_done(); return r
    return send

async def test_add_and_remove_lamps(env, hass_ws_client):
    await env.start(aussen=A[:2], saison=S); send = await client(env, hass_ws_client)
    await env.m.async_update_circuit(A[1], {"mode": "own", "name": "Hof"})
    assert (await send("set_lamps", group="aussen", entity_ids=A[:4]))["success"]
    assert env.m.members["aussen"] == A[:4] and env.m.circuits[A[1]]["name"] == "Hof" and env.entry.options["soc_entity"] == SOC
    await env.go("2026-12-26T16:10:00"); assert A[3] in env.on(*A)
    assert (await send("set_lamps", group="aussen", entity_ids=[A[3], A[1]]))["success"] and env.m.members["aussen"] == [A[3], A[1]]
    for bad in ([S[0]], [A[0], A[0]], ["sensor.x"], ["switch.lampen_zeit_alle_lampen"], ["light.X y"]):
        assert not (await send("set_lamps", group="aussen", entity_ids=bad))["success"], bad
    assert env.m.members["aussen"] == [A[3], A[1]]
    assert (await send("set_lamps", group="saison", entity_ids=[]))["success"]
    s = env.m.snapshot()["groups"]; assert [g["id"] for g in s] == ["aussen", "saison"] and s[1]["circuits"] == [] and s[1]["next"] is None
    assert (await send("set_lamps", group="saison", entity_ids=S[:1]))["success"] and env.m.members["saison"] == S[:1]

async def test_zone_lifecycle(env, hass_ws_client):
    await env.start(); h = env.hass; send = await client(env, hass_ws_client)
    dev = dr.async_get(h).async_get_or_create(config_entry_id=env.entry.entry_id, identifiers={("x", "1")}); reg = er.async_get(h)
    m = reg.async_get_or_create("binary_sensor", "hue", "1", suggested_object_id="b", device_id=dev.id, original_device_class="motion").entity_id
    l = reg.async_get_or_create("sensor", "hue", "2", suggested_object_id="l", device_id=dev.id, original_device_class="illuminance").entity_id
    assert (await send("suggest", motion=m))["result"] == {"lux": l}
    r = await send("save_zone", name=" Hof ", motion=m, motion_extra=[m, "binary_sensor.zwei", "binary_sensor.zwei"], lamps=[A[0]], lux=l)
    z = r["result"]["zone"]; zone = env.m.motion.zones[z]
    assert (zone.name, zone.motions, zone.lamps, zone.lux) == ("Hof", [m, "binary_sensor.zwei"], [A[0]], l)
    assert h.states.get("switch.hof_dauerlicht").state == "off"
    h.states.async_set(l, "3"); h.states.async_set(m, "on"); await h.async_block_till_done(); assert env.on(*A) == [A[0]]
    h.states.async_set(m, "off"); await env.m.motion.async_update_zone(z, {"lux_max": 77})
    assert (await send("save_zone", zone=z, name="Garten", motion=m, lamps=[A[0], A[1]], blocker="input_boolean.party"))["success"]
    zone = env.m.motion.zones[z]; assert (zone.name, zone.lamps, zone.lux, zone.blocker, zone.settings["lux_max"]) == ("Garten", A[:2], None, "input_boolean.party", 77)
    for bad in (dict(name=" ", motion=m, lamps=[A[0]]), dict(name="x", motion=m, lamps=[]), dict(name="x", motion="light.x", lamps=[A[0]]), dict(name="x", motion=m, lamps=["switch.lampen_zeit_alle_lampen"]), dict(zone="weg", name="x", motion=m, lamps=[A[0]])):
        assert not (await send("save_zone", **bad))["success"], bad
    h.states.async_set(m, "on"); await h.async_block_till_done(); assert A[0] in env.on(*A)
    assert (await send("remove_zone", zone=z))["success"] and not env.m.motion.zones and env.on(*A) == [] and h.states.get("switch.hof_dauerlicht") is None
    assert not (await send("remove_zone", zone=z))["success"]

async def test_admin_only(env, hass_ws_client, hass_read_only_access_token):
    await env.start(); send = await client(env, hass_ws_client, hass_read_only_access_token)
    for c, k in (("set_lamps", dict(group="aussen", entity_ids=[])), ("save_zone", dict(name="x", motion="binary_sensor.b", lamps=[A[0]])), ("remove_zone", dict(zone="x")), ("suggest", dict(motion="binary_sensor.b"))):
        assert (await send(c, **k))["error"]["code"] == "unauthorized"
    assert env.m.members["aussen"] == A

async def test_panel_stays_during_reload(env):
    from homeassistant.components.frontend import DATA_PANELS
    from homeassistant.config_entries import ConfigEntryDisabler
    await env.start(); h, e = env.hass, env.entry; panel = h.data[DATA_PANELS]["aussenbeleuchtung"]
    await h.config_entries.async_reload(e.entry_id); assert h.data[DATA_PANELS]["aussenbeleuchtung"] is panel
    await h.config_entries.async_set_disabled_by(e.entry_id, ConfigEntryDisabler.USER); assert "aussenbeleuchtung" not in h.data[DATA_PANELS]
    await h.config_entries.async_set_disabled_by(e.entry_id, None); await h.async_block_till_done(); assert "aussenbeleuchtung" in h.data[DATA_PANELS]
    await h.config_entries.async_remove(e.entry_id); assert "aussenbeleuchtung" not in h.data[DATA_PANELS]
