"""The integration in a real Home Assistant core, talking Modbus TCP."""

import json
from pathlib import Path

from modbus_connection import ModbusTcpParams

from homeassistant.components.modbus import async_get_temporary_unit
from homeassistant.config_entries import (
    SOURCE_RECONFIGURE,
    SOURCE_USER,
    ConfigEntryState,
)
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

DOMAIN = "abb_b2x"


def _input(gateway, unit=1, **extra):
    return {"host": "127.0.0.1", "port": gateway.port, "unit_id": unit, **extra}


async def _submit(hass, user_input):
    flow = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert flow["type"] == "form", flow
    result = await hass.config_entries.flow.async_configure(flow["flow_id"], user_input)
    await hass.async_block_till_done()
    return result


async def _add(hass, gateway, unit=1, name="Ground floor"):
    result = await _submit(hass, _input(gateway, unit, name=name))
    assert result["type"] == "create_entry", result
    return result["result"]


def _state(hass, entry, key):
    entity_id = er.async_get(hass).async_get_entity_id(
        "sensor", DOMAIN, f"{entry.unique_id}_{key}"
    )
    assert entity_id, key
    return hass.states.get(entity_id)


def _enable(hass, entry, key):
    registry = er.async_get(hass)
    entity_id = registry.async_get_entity_id(
        "sensor", DOMAIN, f"{entry.unique_id}_{key}"
    )
    registry.async_update_entity(entity_id, disabled_by=None)


def _keys(hass, entry):
    entities = er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    prefix = f"{entry.unique_id}_"
    return {
        entity.unique_id.removeprefix(prefix): not entity.disabled
        for entity in entities
    }


async def test_add_a_meter(hass, gateway) -> None:
    """Name, device, units and values arrive, and nothing is ever written."""
    entry = await _add(hass, gateway)
    assert entry.state is ConfigEntryState.LOADED
    assert (entry.title, entry.unique_id) == ("Ground floor", "12345678")

    [device] = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    assert (device.name, device.model) == ("Ground floor", "B23 112-100")
    assert (device.serial_number, device.sw_version) == ("12345678", "2.18.0")

    for key, value, unit in (
        ("voltage_l1", 229.6, "V"),
        ("current_l1", 4.44, "A"),
        ("active_power", 1493.84, "W"),
        ("active_power_l2", -2.0, "W"),
        ("frequency", 50.08, "Hz"),
        ("power_factor", 0.738, None),
        ("active_energy_import", 60749.38, "kWh"),
    ):
        state = _state(hass, entry, key)
        assert float(state.state) == value, key
        assert state.attributes.get("unit_of_measurement") == unit, key
    energy = _state(hass, entry, "active_energy_import").attributes
    assert energy["state_class"] == "total_increasing"
    assert energy["device_class"] == "energy"
    assert gateway.functions == {3}, "the integration must never write"


async def test_only_measured_values_become_sensors(hass, gateway) -> None:
    """A simple meter gets few sensors, a full one gets all of them."""
    gateway.add_meter(2, 22222222)
    gateway.measure_everything(2)
    simple = _keys(hass, await _add(hass, gateway))
    full = _keys(hass, await _add(hass, gateway, 2, "Attic"))

    from custom_components.abb_b2x.sensor import SENSORS

    assert set(full) == {description.key for description in SENSORS}
    missing = set(full) - set(simple)
    assert missing == {
        "current_n",
        *(
            f"{kind}_power{phase}"
            for kind in ("reactive", "apparent")
            for phase in ("", "_l1", "_l2", "_l3")
        ),
        "active_energy_export",
        "active_energy_net",
        *(
            f"{kind}_energy_{direction}"
            for kind in ("reactive", "apparent")
            for direction in ("import", "export", "net")
        ),
        *(f"active_energy_import_l{phase}" for phase in (1, 2, 3)),
    }
    assert {key for key, enabled in full.items() if enabled} == {
        *(f"voltage_l{phase}" for phase in (1, 2, 3)),
        *(f"current_l{phase}" for phase in (1, 2, 3)),
        *(f"active_power{phase}" for phase in ("", "_l1", "_l2", "_l3")),
        "frequency",
        "power_factor",
        "active_energy_import",
        "active_energy_export",
    }


async def test_a_single_phase_meter(hass, gateway) -> None:
    """A B21 gets no sensors for the phases it does not have."""
    invalid = "ffff ffff"
    gateway.set(1, 0x5B02, " ".join([invalid] * 5))
    gateway.set(1, 0x5B0E, " ".join([invalid] * 3))
    gateway.set(1, 0x5B18, "7fff ffff 7fff ffff")
    keys = _keys(hass, await _add(hass, gateway))
    assert "voltage_l1" in keys
    assert "power_factor_l1" in keys
    assert not [key for key in keys if "l2" in key or "l3" in key]


async def test_a_value_may_be_invalid_for_a_while(hass, gateway) -> None:
    """Without current there is no power factor; the sensor exists anyway."""
    gateway.set(1, 0x5B3A, "7fff")
    entry = await _add(hass, gateway)
    assert _state(hass, entry, "power_factor").state == "unknown"
    gateway.set(1, 0x5B3A, "03e8")
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert float(_state(hass, entry, "power_factor").state) == 1


async def test_a_dead_phase_during_a_restart(hass, gateway) -> None:
    """Sensors that exist are not lost when a phase is missing at the start."""
    entry = await _add(hass, gateway)
    gateway.set(1, 0x5B02, "ffff ffff")
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert _state(hass, entry, "voltage_l2").state == "unknown"
    gateway.set(1, 0x5B02, "0000 08f9")
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert _state(hass, entry, "voltage_l2").state == "229.7"


async def test_only_blocks_in_use_are_read(hass, gateway) -> None:
    """Energy is read once a minute, energy per phase only if it is enabled."""
    gateway.measure_everything(1)
    entry = await _add(hass, gateway)
    gateway.requests.clear()
    for _ in range(3):
        await entry.runtime_data.async_refresh()
    assert [address for _, address, _ in gateway.requests] == [0x5B00] * 3

    entry.runtime_data._due.clear()
    gateway.requests.clear()
    await entry.runtime_data.async_refresh()
    assert [address for _, address, _ in gateway.requests] == [0x5B00, 0x5000]

    _enable(hass, entry, "active_energy_import_l2")
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert float(_state(hass, entry, "active_energy_import_l2").state) == 0.02


async def test_missing_registers_do_not_break_the_meter(hass, gateway) -> None:
    """Firmware that refuses the energy per phase keeps working without it."""
    gateway.exceptions[0x5460] = 2
    entry = await _add(hass, gateway)
    assert entry.state is ConfigEntryState.LOADED
    assert "active_energy_import_l1" not in _keys(hass, entry)
    assert _state(hass, entry, "voltage_l1").state == "229.6"


async def test_a_busy_gateway_does_not_freeze_the_energy(hass, gateway) -> None:
    """Only a missing register is given up on, any other refusal is asked again."""
    entry = await _add(hass, gateway)
    gateway.exceptions[0x5000] = 11
    gateway.set(1, 0x5000, "0000 0000 005c b29e")
    entry.runtime_data._due.clear()
    await entry.runtime_data.async_refresh()
    gateway.exceptions.clear()
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert float(_state(hass, entry, "active_energy_import").state) == 60750.38


async def test_an_incomplete_start_is_repeated(hass, gateway) -> None:
    """Sensors must not be missing because their first answer got lost."""
    entry = await _add(hass, gateway)
    gateway.silent_at.add(0x5000)
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_RETRY
    gateway.silent_at.clear()
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    assert float(_state(hass, entry, "active_energy_import").state) == 60749.38


async def test_two_meters_share_one_connection(hass, gateway) -> None:
    """The form suggests the next address, and the gateway sees a single link."""
    gateway.add_meter(2, 22222222)
    first = await _add(hass, gateway)
    flow = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    suggested = {
        str(marker): marker.default()
        for marker in flow["data_schema"].schema
        if str(marker) != "name"
    }
    assert suggested == _input(gateway, 2)
    hass.config_entries.flow.async_abort(flow["flow_id"])

    before = gateway.connections
    second = await _add(hass, gateway, 2, "Attic")
    assert gateway.connections == before
    assert first.unique_id != second.unique_id

    assert await hass.config_entries.async_unload(first.entry_id)
    await second.runtime_data.async_refresh()
    assert second.runtime_data.last_update_success


async def test_other_integrations_share_the_connection(hass, gateway) -> None:
    """Another device behind the gateway does not open a second link."""
    await _add(hass, gateway)
    before = gateway.connections
    params = ModbusTcpParams(host="127.0.0.1", port=gateway.port)
    async with async_get_temporary_unit(hass, params, 1) as unit:
        assert await unit.read_holding_registers(0x5B2C, 1) == [0x1390]
    assert gateway.connections == before


async def test_a_lost_answer_is_asked_again(hass, gateway) -> None:
    """One lost frame is not even noticed."""
    entry = await _add(hass, gateway)
    gateway.set(1, 0x5B14, "0000 0064")
    gateway.lose = 1
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert float(_state(hass, entry, "active_power").state) == 1


async def test_outage_and_recovery(hass, gateway) -> None:
    """Two failed polls keep the values, the third shows the outage."""
    entry = await _add(hass, gateway)
    gateway.silent = True
    seen = []
    for _ in range(3):
        await entry.runtime_data.async_refresh()
        await hass.async_block_till_done()
        seen.append(_state(hass, entry, "voltage_l1").state)
    assert seen == ["229.6", "229.6", "unavailable"]
    gateway.silent = False
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert _state(hass, entry, "voltage_l1").state == "229.6"


async def test_gateway_restart(hass, gateway) -> None:
    """The link comes back by itself after the gateway was gone."""
    entry = await _add(hass, gateway)
    await gateway.stop()
    await entry.runtime_data.async_refresh()
    await gateway.start()
    for _ in range(3):
        await entry.runtime_data.async_refresh()
    assert entry.runtime_data.last_update_success
    assert entry.runtime_data._failed_polls == 0


async def test_flow_errors(hass, gateway) -> None:
    """Every mistake is named, and the same meter is not added twice."""
    result = await _submit(hass, _input(gateway, 99, name="x"))
    assert result["errors"] == {"base": "cannot_connect"}

    gateway.add_meter(40)
    gateway.set(40, 0x8900, "ffff ffff")
    result = await _submit(hass, _input(gateway, 40, name="x"))
    assert result["errors"] == {"base": "not_abb"}

    gateway.meters[41] = {0x0100: 0}
    result = await _submit(hass, _input(gateway, 41, name="x"))
    assert result["errors"] == {"base": "not_abb"}

    # Correcting the address in the same form works.
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], _input(gateway, 1, name="x")
    )
    assert result["type"] == "create_entry"
    await hass.async_block_till_done()

    result = await _submit(hass, _input(gateway, 1, name="y"))
    assert (result["type"], result["reason"]) == ("abort", "already_configured")


async def test_a_replaced_meter_does_not_take_over_the_history(hass, gateway) -> None:
    """Another serial number at the same address stops the entry."""
    entry = await _add(hass, gateway)
    gateway.set(1, 0x8900, "0099 9999")
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert entry.error_reason_translation_key == "wrong_meter"


async def test_reconfigure_and_options(hass, gateway) -> None:
    """A new Modbus address is accepted for the same meter only."""
    entry = await _add(hass, gateway)
    gateway.add_meter(50)
    gateway.add_meter(51, 99999999)

    async def reconfigure(unit):
        context = {"source": SOURCE_RECONFIGURE, "entry_id": entry.entry_id}
        flow = await hass.config_entries.flow.async_init(DOMAIN, context=context)
        result = await hass.config_entries.flow.async_configure(
            flow["flow_id"], _input(gateway, unit)
        )
        await hass.async_block_till_done()
        return result["reason"]

    assert await reconfigure(51) == "wrong_meter"
    assert await reconfigure(50) == "reconfigure_successful"
    assert entry.data["unit_id"] == 50
    assert entry.state is ConfigEntryState.LOADED

    flow = await hass.config_entries.options.async_init(entry.entry_id)
    await hass.config_entries.options.async_configure(
        flow["flow_id"], {"scan_interval": 10}
    )
    await hass.async_block_till_done()
    assert entry.runtime_data.update_interval.total_seconds() == 10


def test_translations_are_complete() -> None:
    """German and English have the same keys, and every sensor key has a name."""
    folder = Path(__file__).parents[1] / "custom_components" / DOMAIN / "translations"

    def keys(node, prefix=""):
        if not isinstance(node, dict):
            assert node
            return {prefix}
        return {k for name, sub in node.items() for k in keys(sub, f"{prefix}.{name}")}

    de, en = (
        json.loads((folder / f"{lang}.json").read_text("utf-8"))
        for lang in ("de", "en")
    )
    assert keys(de) == keys(en)

    from custom_components.abb_b2x.sensor import SENSORS

    assert {s.translation_key for s in SENSORS if s.translation_key} == set(
        en["entity"]["sensor"]
    )
