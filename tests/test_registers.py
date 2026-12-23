"""Decoding, checked against the register tables of the manual."""

import pytest

from custom_components.abb_b2x.registers import (
    BLOCKS,
    ENERGY,
    INSTANT,
    decode_identity,
)

from .conftest import identity, words

# Start register of each value, copied from chapter 9.3 of the manual.
MANUAL = {
    "voltage_l1": 0x5B00,
    "voltage_l3": 0x5B04,
    "voltage_l1_l2": 0x5B06,
    "voltage_l2_l3": 0x5B08,
    "voltage_l1_l3": 0x5B0A,
    "current_l1": 0x5B0C,
    "current_n": 0x5B12,
    "active_power": 0x5B14,
    "active_power_l3": 0x5B1A,
    "reactive_power": 0x5B1C,
    "reactive_power_l3": 0x5B22,
    "apparent_power": 0x5B24,
    "apparent_power_l3": 0x5B2A,
    "frequency": 0x5B2C,
    "phase_angle": 0x5B2D,
    "phase_angle_l3": 0x5B30,
    "power_factor": 0x5B3A,
    "power_factor_l3": 0x5B3D,
    "quadrant": 0x5B3E,
    "quadrant_l3": 0x5B41,
    "active_energy_import": 0x5000,
    "active_energy_export": 0x5004,
    "active_energy_net": 0x5008,
    "reactive_energy_import": 0x500C,
    "reactive_energy_export": 0x5010,
    "reactive_energy_net": 0x5014,
    "apparent_energy_import": 0x5018,
    "apparent_energy_export": 0x501C,
    "apparent_energy_net": 0x5020,
    "active_energy_import_l1": 0x5460,
    "active_energy_import_l2": 0x5464,
    "active_energy_import_l3": 0x5468,
}


def test_addresses_match_the_manual() -> None:
    """Every row of registers starts and ends where the manual says."""
    addresses = {r.key: r.address for block in BLOCKS for r in block.registers}
    assert {key: addresses[key] for key in MANUAL} == MANUAL


def test_blocks_fit_into_one_request() -> None:
    """The meter answers up to 125 registers, and no key is used twice."""
    keys = [register.key for block in BLOCKS for register in block.registers]
    assert len(keys) == len(set(keys))
    assert [(b.address, b.count) for b in BLOCKS] == [
        (0x5B00, 66),
        (0x5000, 36),
        (0x5460, 12),
    ]


def _instant(address: int, hex_words: str) -> dict[str, float | None]:
    raw = [0] * INSTANT.count
    values = words(hex_words)
    for offset, word in enumerate(values):
        raw[address - 0x5B00 + offset] = word
    return INSTANT.decode(raw)


@pytest.mark.parametrize(
    ("address", "raw", "key", "value"),
    [
        (0x5B00, "0000 08f8", "voltage_l1", 229.6),
        (0x5B0C, "0000 01bc", "current_l1", 4.44),
        (0x5B14, "0002 4788", "active_power", 1493.84),
        (0x5B1C, "fffe 3205", "reactive_power", -1182.67),
        (0x5B2C, "1390", "frequency", 50.08),
        (0x5B2D, "fe57", "phase_angle", -42.5),
        (0x5B3A, "02e2", "power_factor", 0.738),
        (0x5B3E, "0004", "quadrant", 4),
        # "Invalid" differs between signed and unsigned values.
        (0x5B12, "ffff ffff", "current_n", None),
        (0x5B12, "7fff ffff", "current_n", 21474836.47),
        (0x5B1C, "7fff ffff", "reactive_power", None),
        (0x5B1C, "ffff ffff", "reactive_power", -0.01),
        (0x5B3A, "7fff", "power_factor", None),
        (0x5B3E, "ffff", "quadrant", None),
    ],
)
def test_instant_values(address, raw, key, value) -> None:
    """Scale, sign and the marker for values that are not measured."""
    assert _instant(address, raw)[key] == value


def test_energy() -> None:
    """Counters have 64 bits, and only the net values have a sign."""
    raw = words(
        "0000 0000 0000 0015  0000 0001 0000 0000  ffff ffff ffff ff9c"
        + "  ffff ffff ffff ffff" * 2
        + "  7fff ffff ffff ffff"
        + "  0000 0000 0000 0000" * 3
    )
    values = ENERGY.decode(raw)
    assert values["active_energy_import"] == 0.21
    assert values["active_energy_export"] == 42949672.96
    assert values["active_energy_net"] == -1.0
    assert values["reactive_energy_import"] is None
    assert values["reactive_energy_net"] is None
    assert values["apparent_energy_net"] == 0


def test_a_short_answer_is_refused() -> None:
    """Never publish values from a truncated answer."""
    with pytest.raises(ValueError, match="Expected 66"):
        INSTANT.decode([0] * 65)


def test_identity() -> None:
    """Texts are padded with zeros."""
    first, second = identity(12345678)
    info = decode_identity(words(first), words(second))
    assert info
    assert (info.serial_number, info.model, info.firmware) == (
        "12345678",
        "B23 112-100",
        "2.18.0",
    )


@pytest.mark.parametrize(
    ("serial", "model"),
    [(0, "B23 112-100"), (0xFFFFFFFF, "B23 112-100"), (12345678, ""), (1, "\x01\x02")],
)
def test_other_devices_are_not_an_abb_meter(serial: int, model: str) -> None:
    """A serial number and a readable type are required."""
    first, second = identity(serial, model)
    assert decode_identity(words(first), words(second)) is None


def test_unreadable_type() -> None:
    """Unused registers are all ones, which is no text."""
    first, _ = identity(12345678)
    assert decode_identity(words(first), [0xFFFF] * 6) is None
    assert decode_identity(words(first)[:4], [0xFFFF] * 6) is None
