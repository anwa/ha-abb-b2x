"""ABB B21, B23 and B24 meters over Home Assistant's shared Modbus connections."""

from __future__ import annotations

from modbus_connection import ModbusError, ModbusTcpParams

from homeassistant.components.modbus import async_get_unit
from homeassistant.const import CONF_HOST, CONF_PORT, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryError, ConfigEntryNotReady

from .const import CONF_UNIT_ID, DOMAIN
from .coordinator import ABBConfigEntry, ABBCoordinator
from .meter import ABBMeter, NotAnABBMeterError

PLATFORMS = [Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: ABBConfigEntry) -> bool:
    """Set up one meter."""
    unit = async_get_unit(
        hass,
        entry,
        ModbusTcpParams(host=entry.data[CONF_HOST], port=entry.data[CONF_PORT]),
        entry.data[CONF_UNIT_ID],
    )
    meter = ABBMeter(unit)
    try:
        info = await meter.async_identify()
    except (ModbusError, OSError) as err:
        raise ConfigEntryNotReady(
            translation_domain=DOMAIN,
            translation_key="cannot_connect",
            translation_placeholders={"error": str(err)},
        ) from err
    except NotAnABBMeterError as err:
        raise ConfigEntryError(
            translation_domain=DOMAIN, translation_key="not_abb"
        ) from err
    # Never mix the history of two meters, e.g. after a meter was replaced.
    if info.serial_number != entry.unique_id:
        raise ConfigEntryError(translation_domain=DOMAIN, translation_key="wrong_meter")

    coordinator = ABBCoordinator(hass, entry, meter, info)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ABBConfigEntry) -> bool:
    """Unload a meter; the shared connection closes behind the last one."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
