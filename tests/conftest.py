import custom_components.aussenbeleuchtung  # noqa
import pytest
from datetime import timedelta
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

A = [f"input_boolean.a{i}" for i in range(1, 6)]
S = [f"input_boolean.s{i}" for i in range(1, 8)]
SOC = "sensor.soc"

@pytest.fixture(autouse=True)
def _custom(enable_custom_integrations):
    yield

@pytest.fixture
async def env(hass, freezer):
    """Berlin, 26.12.2026, 12:00: Aufgang ~08:15, Untergang ~15:57."""
    await hass.config.async_set_time_zone("Europe/Berlin")
    hass.config.latitude, hass.config.longitude = 52.52, 13.4
    freezer.move_to("2026-12-26 11:00:00+00:00")
    hass.config.language = "de"
    assert await async_setup_component(hass, "homeassistant", {})
    assert await async_setup_component(hass, "input_boolean",
        {"input_boolean": {e.split(".")[1]: {} for e in A + S}})
    hass.states.async_set(SOC, "80")
    class Env:
        def __init__(self): self.hass = hass; self.entry = None
        async def start(self, **opt):
            self.entry = MockConfigEntry(domain="aussenbeleuchtung", title="x",
                options={"aussen": A, "saison": S, "soc_entity": SOC} | opt)
            self.entry.add_to_hass(hass)
            assert await hass.config_entries.async_setup(self.entry.entry_id)
            await hass.async_block_till_done()
            return self.entry.runtime_data
        @property
        def m(self): return self.entry.runtime_data
        async def go(self, local):
            t = dt_util.parse_datetime(local).replace(tzinfo=dt_util.get_default_time_zone())
            freezer.move_to(t)
            async_fire_time_changed(hass, t)
            await hass.async_block_till_done()
        def on(self, *ids): return [e for e in ids if hass.states.get(e).state == "on"]
        async def manual(self, eid, on):
            await hass.services.async_call("input_boolean", "turn_on" if on else "turn_off", {"entity_id": eid}, blocking=True)
            await hass.async_block_till_done()
    return Env()
