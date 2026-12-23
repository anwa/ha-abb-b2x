"""Poll one ABB meter."""

from __future__ import annotations

from datetime import timedelta
import logging
import time

from modbus_connection import IllegalDataAddressError, ModbusError

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_SCAN_INTERVAL
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import DEFAULT_SCAN_INTERVAL, DOMAIN, MAX_FAILED_POLLS
from .meter import ABBMeter
from .registers import BLOCKS, INSTANT, Block, MeterInfo

_LOGGER = logging.getLogger(__name__)

type ABBConfigEntry = ConfigEntry[ABBCoordinator]


class ABBCoordinator(DataUpdateCoordinator[dict[str, float | None]]):
    """Read the blocks that enabled entities need, each at its own pace."""

    config_entry: ABBConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ABBConfigEntry,
        meter: ABBMeter,
        info: MeterInfo,
    ) -> None:
        """Set up the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {entry.title}",
            update_interval=timedelta(
                seconds=entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
            ),
        )
        self.meter = meter
        self.info = info
        self._values: dict[str, float | None] = {}
        self._due: dict[str, float | None] = {}
        self._unsupported: set[str] = set()
        self._failed_polls = 0
        self._complete = False

    async def _async_update_data(self) -> dict[str, float | None]:
        """Read what is due, riding out a few failed polls on the last values."""
        try:
            for block in self._blocks_to_read():
                await self._async_read_block(block)
        except (ModbusError, OSError) as err:
            self._failed_polls += 1
            # The first poll decides which sensors exist, so it has to be complete.
            if not self._complete or self._failed_polls >= MAX_FAILED_POLLS:
                raise UpdateFailed(f"Meter does not answer: {err}") from err
            _LOGGER.debug("Failed poll %d: %s", self._failed_polls, err)
        else:
            self._failed_polls = 0
            self._complete = True
        return dict(self._values)

    def _blocks_to_read(self) -> list[Block]:
        """Return the blocks that are in use and due."""
        # Before the entities exist, read everything once: the answer tells which
        # values this variant of the meter measures.
        wanted = set(self.async_contexts()) or {block.name for block in BLOCKS}
        now = time.monotonic()
        return [
            block
            for block in BLOCKS
            if block.name in wanted
            and block.name not in self._unsupported
            and now >= self._due.get(block.name, 0)
        ]

    async def _async_read_block(self, block: Block) -> None:
        """Read one block and note when it is due again."""
        try:
            self._values.update(await self.meter.async_read_block(block))
        except IllegalDataAddressError as err:
            if block is INSTANT:
                raise
            # Other exceptions, such as a busy gateway, may be over on the next poll.
            _LOGGER.info("Meter does not offer block %s: %s", block.name, err)
            self._unsupported.add(block.name)
        self._due[block.name] = time.monotonic() + block.interval
