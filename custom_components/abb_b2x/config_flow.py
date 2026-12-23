"""Set up ABB meters in the UI."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from modbus_connection import ModbusError, ModbusTcpParams
import probatio

from homeassistant.components.modbus import async_get_temporary_unit
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_HOST, CONF_NAME, CONF_PORT, CONF_SCAN_INTERVAL
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    TextSelector,
)

from .const import (
    CONF_UNIT_ID,
    DEFAULT_PORT,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    MAX_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
)
from .meter import ABBMeter, NotAnABBMeterError
from .registers import MeterInfo


def _whole_number(minimum: int, maximum: int, unit: str | None = None) -> probatio.All:
    config = NumberSelectorConfig(
        min=minimum, max=maximum, step=1, mode=NumberSelectorMode.BOX
    )
    if unit:
        config["unit_of_measurement"] = unit
    return probatio.All(NumberSelector(config), probatio.Coerce(int))


def _connection_schema(defaults: Mapping[str, Any]) -> dict[Any, Any]:
    return {
        probatio.Required(CONF_HOST, default=defaults.get(CONF_HOST, "")): (
            TextSelector()
        ),
        probatio.Required(CONF_PORT, default=defaults.get(CONF_PORT, DEFAULT_PORT)): (
            _whole_number(1, 65535)
        ),
        probatio.Required(CONF_UNIT_ID, default=defaults.get(CONF_UNIT_ID, 1)): (
            _whole_number(1, 247)
        ),
    }


async def _async_probe(
    hass: HomeAssistant, data: Mapping[str, Any]
) -> tuple[MeterInfo | None, dict[str, str]]:
    """Return the meter behind these settings, or the errors to show."""
    params = ModbusTcpParams(host=data[CONF_HOST], port=data[CONF_PORT])
    try:
        async with async_get_temporary_unit(hass, params, data[CONF_UNIT_ID]) as unit:
            return await ABBMeter(unit).async_identify(), {}
    except NotAnABBMeterError:
        return None, {"base": "not_abb"}
    except (ModbusError, OSError):
        return None, {"base": "cannot_connect"}
    except HomeAssistantError:
        return None, {"base": "device_in_use"}


class ABBConfigFlow(ConfigFlow, domain=DOMAIN):
    """Add or change a meter."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Return the options flow."""
        return ABBOptionsFlow()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Add a meter."""
        errors: dict[str, str] = {}
        if user_input is not None:
            data = {**user_input, CONF_HOST: user_input[CONF_HOST].strip()}
            name = data.pop(CONF_NAME).strip()
            info, errors = await _async_probe(self.hass, data)
            if info:
                await self.async_set_unique_id(info.serial_number)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(title=name or info.model, data=data)

        defaults = user_input or self._next_meter()
        return self.async_show_form(
            step_id="user",
            data_schema=probatio.Schema(
                {
                    probatio.Required(
                        CONF_NAME, default=defaults.get(CONF_NAME, "ABB")
                    ): TextSelector(),
                    **_connection_schema(defaults),
                }
            ),
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change how a meter is reached."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            data = {**user_input, CONF_HOST: user_input[CONF_HOST].strip()}
            info, errors = await _async_probe(self.hass, data)
            if info:
                await self.async_set_unique_id(info.serial_number)
                self._abort_if_unique_id_mismatch(reason="wrong_meter")
                return self.async_update_reload_and_abort(entry, data=data)

        return self.async_show_form(
            step_id="reconfigure",
            data_schema=probatio.Schema(_connection_schema(user_input or entry.data)),
            errors=errors,
        )

    def _next_meter(self) -> dict[str, Any]:
        """Suggest the gateway of the last meter and the next address."""
        entries = self._async_current_entries(include_ignore=False)
        if not entries:
            return {}
        last = entries[-1].data
        return {**last, CONF_UNIT_ID: min(last[CONF_UNIT_ID] + 1, 247)}


class ABBOptionsFlow(OptionsFlowWithReload):
    """Change how often the meter is read."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the interval."""
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        current = self.config_entry.options.get(
            CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL
        )
        return self.async_show_form(
            step_id="init",
            data_schema=probatio.Schema(
                {
                    probatio.Required(CONF_SCAN_INTERVAL, default=current): (
                        _whole_number(MIN_SCAN_INTERVAL, MAX_SCAN_INTERVAL, "s")
                    )
                }
            ),
        )
