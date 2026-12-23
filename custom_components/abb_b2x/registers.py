"""Register map from ABB's user manual for the B23 and B24, chapter 9.3.

All registers are holding registers, high word first. Nothing here does any I/O.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass


@dataclass(frozen=True, kw_only=True)
class Register:
    """One measured value: an integer times 10^-decimals."""

    key: str
    address: int
    decimals: int
    words: int = 2
    signed: bool = False

    def decode(self, words: Sequence[int]) -> float | None:
        """Return the value, or None if the meter reports it as invalid."""
        raw = b"".join(word.to_bytes(2) for word in words)
        number = int.from_bytes(raw, signed=self.signed)
        # The highest possible number stands for "not measured".
        if number == (1 << (16 * self.words - self.signed)) - 1:
            return None
        return round(number / 10**self.decimals, self.decimals)


@dataclass(frozen=True, kw_only=True)
class Block:
    """Registers that are read with a single request."""

    name: str
    registers: tuple[Register, ...]
    interval: float
    """Seconds between two reads; 0 reads the block on every poll."""

    @property
    def address(self) -> int:
        """First register of the block."""
        return min(register.address for register in self.registers)

    @property
    def count(self) -> int:
        """Number of registers from the first to the last value."""
        return max(r.address + r.words for r in self.registers) - self.address

    def decode(self, words: Sequence[int]) -> dict[str, float | None]:
        """Turn the raw words of this block into values."""
        if len(words) != self.count:
            raise ValueError(f"Expected {self.count} registers, got {len(words)}")
        return {
            register.key: register.decode(
                words[register.address - self.address :][: register.words]
            )
            for register in self.registers
        }


def _row(
    keys: Sequence[str],
    address: int,
    decimals: int,
    *,
    words: int = 2,
    signed: bool = False,
) -> tuple[Register, ...]:
    """Return registers of the same kind that follow each other."""
    return tuple(
        Register(
            key=key,
            address=address + index * words,
            decimals=decimals,
            words=words,
            signed=signed,
        )
        for index, key in enumerate(keys)
    )


def _total_and_phases(key: str) -> tuple[str, ...]:
    return (key, f"{key}_l1", f"{key}_l2", f"{key}_l3")


INSTANT = Block(
    name="instant",
    interval=0,
    registers=(
        *_row(("voltage_l1", "voltage_l2", "voltage_l3"), 0x5B00, 1),
        *_row(("voltage_l1_l2", "voltage_l2_l3", "voltage_l1_l3"), 0x5B06, 1),
        *_row(("current_l1", "current_l2", "current_l3", "current_n"), 0x5B0C, 2),
        *_row(_total_and_phases("active_power"), 0x5B14, 2, signed=True),
        *_row(_total_and_phases("reactive_power"), 0x5B1C, 2, signed=True),
        *_row(_total_and_phases("apparent_power"), 0x5B24, 2, signed=True),
        Register(key="frequency", address=0x5B2C, decimals=2, words=1),
        *_row(_total_and_phases("phase_angle"), 0x5B2D, 1, words=1, signed=True),
        *_row(_total_and_phases("power_factor"), 0x5B3A, 3, words=1, signed=True),
        *_row(_total_and_phases("quadrant"), 0x5B3E, 0, words=1),
    ),
)

ENERGY = Block(
    name="energy",
    interval=60,
    registers=tuple(
        Register(
            key=f"{kind}_energy_{direction}",
            address=0x5000 + 12 * row + 4 * column,
            decimals=2,
            words=4,
            signed=direction == "net",
        )
        for row, kind in enumerate(("active", "reactive", "apparent"))
        for column, direction in enumerate(("import", "export", "net"))
    ),
)

PHASE_ENERGY = Block(
    name="phase_energy",
    interval=60,
    registers=_row(
        tuple(f"active_energy_import_l{phase}" for phase in (1, 2, 3)),
        0x5460,
        2,
        words=4,
    ),
)

BLOCKS = (INSTANT, ENERGY, PHASE_ENERGY)

# Serial number (2 registers) and, from the ninth register on, the firmware.
IDENTITY_ADDRESS = 0x8900
IDENTITY_COUNT = 16
TYPE_ADDRESS = 0x8960
TYPE_COUNT = 6


@dataclass(frozen=True, kw_only=True)
class MeterInfo:
    """Identity of a meter."""

    serial_number: str
    model: str
    firmware: str


def _text(words: Sequence[int]) -> str | None:
    """Return a text padded with zeros, or None if it is not one."""
    text = b"".join(word.to_bytes(2) for word in words).split(b"\0")[0]
    if not text.isascii() or not (decoded := text.decode("ascii").strip()):
        return None
    return decoded if decoded.isprintable() else None


def decode_identity(
    identity: Sequence[int], designation: Sequence[int]
) -> MeterInfo | None:
    """Return the identity, or None if this is not the answer of an ABB meter."""
    if len(identity) != IDENTITY_COUNT or len(designation) != TYPE_COUNT:
        return None
    serial = identity[0] << 16 | identity[1]
    model = _text(designation)
    if serial in (0, 0xFFFFFFFF) or model is None:
        return None
    return MeterInfo(
        serial_number=str(serial), model=model, firmware=_text(identity[8:]) or ""
    )
