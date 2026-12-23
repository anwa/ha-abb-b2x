"""Read one ABB meter over a Modbus unit handed out by Home Assistant."""

from __future__ import annotations

import logging

from modbus_connection import (
    ClientClosedError,
    IllegalDataAddressError,
    ModbusConnectionError,
    ModbusProtocolError,
    ModbusTimeoutError,
    ModbusUnit,
)

from .registers import (
    IDENTITY_ADDRESS,
    IDENTITY_COUNT,
    TYPE_ADDRESS,
    TYPE_COUNT,
    Block,
    MeterInfo,
    decode_identity,
)

_LOGGER = logging.getLogger(__name__)

REQUEST_TIMEOUT = 2.0
# RS-485 gateways need a short pause between two requests.
MESSAGE_SPACING = 0.05

# A lost or garbled frame. An exception response means the meter did answer.
_LOST_FRAME = (ModbusTimeoutError, ModbusConnectionError, ModbusProtocolError)


class NotAnABBMeterError(Exception):
    """The device answered, but not like an ABB meter."""


class ABBMeter:
    """A B21, B23 or B24. Only ever reads, never writes to the meter."""

    def __init__(self, unit: ModbusUnit) -> None:
        """Wrap the unit; no I/O happens here."""
        self._unit = unit
        unit.require_timeout(REQUEST_TIMEOUT)
        unit.set_message_spacing(MESSAGE_SPACING)

    async def async_identify(self) -> MeterInfo:
        """Read serial number, type and firmware version."""
        try:
            identity = await self._async_read(IDENTITY_ADDRESS, IDENTITY_COUNT)
            designation = await self._async_read(TYPE_ADDRESS, TYPE_COUNT)
        except IllegalDataAddressError as err:
            raise NotAnABBMeterError from err
        if (info := decode_identity(identity, designation)) is None:
            raise NotAnABBMeterError
        return info

    async def async_read_block(self, block: Block) -> dict[str, float | None]:
        """Read all values of a block."""
        return block.decode(await self._async_read(block.address, block.count))

    async def _async_read(self, address: int, count: int) -> list[int]:
        """Read registers, asking once more if the answer got lost."""
        try:
            return await self._unit.read_holding_registers(address, count)
        except ClientClosedError:
            raise
        except _LOST_FRAME as err:
            _LOGGER.debug("Asking again for 0x%04X: %s", address, err)
        return await self._unit.read_holding_registers(address, count)
