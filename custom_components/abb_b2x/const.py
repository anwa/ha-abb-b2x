"""Constants for the ABB B21/B23/B24 integration."""

from typing import Final

DOMAIN: Final = "abb_b2x"
MANUFACTURER: Final = "ABB"

CONF_UNIT_ID: Final = "unit_id"

DEFAULT_PORT: Final = 502
DEFAULT_SCAN_INTERVAL: Final = 5
MIN_SCAN_INTERVAL: Final = 2
MAX_SCAN_INTERVAL: Final = 300

# Polls in a row that may fail before the entities become unavailable.
MAX_FAILED_POLLS: Final = 3
