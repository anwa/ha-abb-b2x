"""A real Home Assistant core against a fake Modbus TCP gateway.

The helper package pytest-homeassistant-custom-component lags behind the Home
Assistant release this integration needs, so the core is set up here.
"""

import asyncio
from pathlib import Path
import struct
import sys

import pytest

from homeassistant import bootstrap, config_entries, loader
from homeassistant.core import HomeAssistant

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))


def words(hex_words: str) -> list[int]:
    """Parse registers written as hexadecimal words."""
    return [int(word, 16) for word in hex_words.split()]


# Made-up values in the format of the manual; "invalid" is what the meter reports
# for values it does not measure.
VOLTAGES = "0000 08f8 0000 08f9 0000 08fa 0000 0f8e 0000 0f85 0000 0f87"
CURRENTS = "0000 01bc 0000 0131 0000 0085 ffff ffff"
POWERS = "0002 4788 0001 25ad ffff ff38 0000 5cc3"
INVALID_LONG = "7fff ffff"
INVALID_WORD = "7fff"


def identity(serial: int, model: str = "B23 112-100", firmware: str = "2.18.0"):
    """Return the registers from 0x8900 and from 0x8960."""
    first = serial.to_bytes(4) + b"\xff" * 12 + firmware.encode().ljust(16, b"\0")
    second = model.encode().ljust(12, b"\0")
    return first.hex(" ", 2), second.hex(" ", 2)


class FakeGateway:
    """A Modbus TCP gateway with ABB meters behind it."""

    def __init__(self) -> None:
        """Start with one meter at address 1."""
        self.meters: dict[int, dict[int, int]] = {}
        self.requests: list[tuple[int, int, int]] = []
        self.functions: set[int] = set()
        self.connections = 0
        self.lose = 0
        self.silent = False
        self.silent_at: set[int] = set()
        self.exceptions: dict[int, int] = {}
        self.port = 0
        self._server: asyncio.Server | None = None
        self._writers: set[asyncio.StreamWriter] = set()
        self.add_meter(1)

    def add_meter(self, unit: int, serial: int = 12345678) -> None:
        """Add a three-phase meter that measures active power and import only."""
        # Reading unused registers is allowed; they are "invalid".
        self.meters[unit] = {
            address: 0xFFFF
            for start, stop in ((0x5000, 0x5C00), (0x8900, 0x8970))
            for address in range(start, stop)
        }
        self.set(unit, 0x5000, "0000 0000 005c b23a")
        self.set(unit, 0x5008, "7fff ffff ffff ffff")
        self.set(unit, 0x5014, "7fff ffff ffff ffff")
        self.set(unit, 0x5020, "7fff ffff ffff ffff")
        self.set(unit, 0x5B00, f"{VOLTAGES} {CURRENTS} {POWERS}")
        self.set(unit, 0x5B1C, " ".join([INVALID_LONG] * 8))
        self.set(unit, 0x5B2C, "1390")
        self.set(unit, 0x5B2D, " ".join([INVALID_WORD] * 13))
        self.set(unit, 0x5B3A, "02e2 7fff 7fff 7fff")
        first, second = identity(serial)
        self.set(unit, 0x8900, first)
        self.set(unit, 0x8960, second)

    def measure_everything(self, unit: int) -> None:
        """Turn a meter into the variant with reactive power and export."""
        self.set(unit, 0x5004, "0000 0000 001a fd13")
        self.set(unit, 0x5008, "ffff ffff ffed 982c")
        self.set(unit, 0x500C, "0000 0000 0000 03c3")
        self.set(unit, 0x5010, "0000 0000 0009 523e")
        self.set(unit, 0x5014, "ffff ffff fff6 b185")
        self.set(unit, 0x5018, "0000 0000 000b 13bf")
        self.set(unit, 0x501C, "0000 0000 001b e83c")
        self.set(unit, 0x5020, "ffff ffff ffef 2b83")
        self.set(unit, 0x5460, "0000 0000 0000 0001" + " 0000 0000 0000 0002" * 2)
        self.set(unit, 0x5B12, "0000 0007")
        self.set(unit, 0x5B1C, "fffe 3205 fffe f40d ffff 874b ffff b458")
        self.set(unit, 0x5B24, "0003 1c3b 0001 9a5d 0001 11a6 0000 7747")
        self.set(unit, 0x5B2D, "fe57 fe57 fe80 fe80")
        self.set(unit, 0x5B3B, "02b9 031d 02c6")
        self.set(unit, 0x5B3E, "0004 0004 0004 0001")

    def set(self, unit: int, address: int, hex_words: str) -> None:
        """Write registers of a meter."""
        for offset, word in enumerate(words(hex_words)):
            self.meters[unit][address + offset] = word

    async def start(self) -> None:
        """Listen on a free port."""
        self._server = await asyncio.start_server(self._serve, "127.0.0.1", self.port)
        self.port = self._server.sockets[0].getsockname()[1]

    async def stop(self) -> None:
        """Drop all links."""
        assert self._server
        self._server.close()
        for writer in list(self._writers):
            writer.close()
        await asyncio.sleep(0)

    async def _serve(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        self.connections += 1
        self._writers.add(writer)
        try:
            while True:
                header = await reader.readexactly(7)
                transaction, _, length, unit = struct.unpack(">HHHB", header)
                pdu = await reader.readexactly(length - 1)
                function, address, count = struct.unpack(">BHH", pdu[:5])
                self.requests.append((unit, address, count))
                self.functions.add(function)
                if self.silent or address in self.silent_at or unit not in self.meters:
                    continue
                if self.lose:
                    self.lose -= 1
                    continue
                registers = self.meters[unit]
                asked = range(address, address + count)
                if any(a not in registers for a in asked):
                    answer = struct.pack(">BB", function | 0x80, 2)
                elif code := self.exceptions.get(address):
                    answer = struct.pack(">BB", function | 0x80, code)
                else:
                    data = b"".join(registers[a].to_bytes(2) for a in asked)
                    answer = struct.pack(">BB", function, len(data)) + data
                writer.write(
                    struct.pack(">HHHB", transaction, 0, len(answer) + 1, unit) + answer
                )
                await writer.drain()
        except asyncio.IncompleteReadError, ConnectionError:
            pass
        finally:
            self._writers.discard(writer)
            writer.close()


@pytest.fixture
async def gateway():
    """A running gateway."""
    fake = FakeGateway()
    await fake.start()
    yield fake
    await fake.stop()


@pytest.fixture(autouse=True)
def fast_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    """Do not wait two seconds for every lost answer."""
    monkeypatch.setattr("custom_components.abb_b2x.meter.REQUEST_TIMEOUT", 0.2)
    monkeypatch.setattr("modbus_connection.tmodbus.DEFAULT_TIMEOUT", 0.2, raising=False)


@pytest.fixture
async def hass(tmp_path: Path):
    """A running Home Assistant that finds the integration."""
    hass = HomeAssistant(str(tmp_path))
    hass.config.skip_pip = True
    loader.async_setup(hass)
    hass.config_entries = config_entries.ConfigEntries(hass, {})
    await bootstrap.async_load_base_functionality(hass)
    integration = loader.Integration.resolve_from_root(
        hass, sys.modules["custom_components"], "abb_b2x"
    )
    assert integration
    hass.data[loader.DATA_CUSTOM_COMPONENTS] = {"abb_b2x": integration}
    yield hass
    await hass.async_stop(force=True)
