"""Sensors of an ABB meter."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    DEGREE,
    UnitOfApparentPower,
    UnitOfElectricCurrent,
    UnitOfElectricPotential,
    UnitOfEnergy,
    UnitOfFrequency,
    UnitOfPower,
    UnitOfReactiveEnergy,
    UnitOfReactivePower,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, MANUFACTURER
from .coordinator import ABBConfigEntry, ABBCoordinator
from .registers import ENERGY, INSTANT, PHASE_ENERGY, Block

# The coordinator does all the reading.
PARALLEL_UPDATES = 0

MEASUREMENT = SensorStateClass.MEASUREMENT
# Home Assistant has no unit and no device class for apparent energy.
KILO_VOLT_AMPERE_HOUR = "kVAh"


@dataclass(frozen=True, kw_only=True)
class ABBSensorDescription(SensorEntityDescription):
    """A sensor and the block its value comes from."""

    block: Block
    requires: tuple[str, ...]
    """The sensor exists if the meter reports all of these values.

    Power factors, for example, are also invalid while no current flows, so they
    cannot tell by themselves whether the meter measures them.
    """


def _sensors(
    keys: Iterable[str],
    *,
    block: Block = INSTANT,
    device_class: SensorDeviceClass | None = None,
    unit: str | None = None,
    state_class: SensorStateClass | None = MEASUREMENT,
    precision: int,
    enabled: bool = False,
    requires: tuple[str, ...] | None = None,
) -> tuple[ABBSensorDescription, ...]:
    """Describe sensors of the same kind; by default each requires its own value."""
    return tuple(
        ABBSensorDescription(
            key=key,
            translation_key=key,
            block=block,
            device_class=device_class,
            native_unit_of_measurement=unit,
            state_class=state_class,
            suggested_display_precision=precision,
            entity_registry_enabled_default=enabled,
            requires=(key,) if requires is None else requires,
        )
        for key in keys
    )


def _per_phase(
    key: str,
    *,
    device_class: SensorDeviceClass | None = None,
    unit: str | None = None,
    state_class: SensorStateClass | None = MEASUREMENT,
    precision: int,
    total_enabled: bool = False,
) -> tuple[ABBSensorDescription, ...]:
    """Describe a value that is invalid at times: in total and for each phase."""
    total = _sensors(
        (key,),
        device_class=device_class,
        unit=unit,
        state_class=state_class,
        precision=precision,
        enabled=total_enabled,
        requires=(),
    )
    phases = tuple(
        description
        for phase in ("l1", "l2", "l3")
        for description in _sensors(
            (f"{key}_{phase}",),
            device_class=device_class,
            unit=unit,
            state_class=state_class,
            precision=precision,
            requires=(f"voltage_{phase}",),
        )
    )
    return total + phases


def _energies(
    kind: str, device_class: SensorDeviceClass | None, unit: str, *, enabled: bool
) -> tuple[ABBSensorDescription, ...]:
    """Describe the three counters of one kind of energy."""
    return (
        *_sensors(
            (f"{kind}_energy_import", f"{kind}_energy_export"),
            block=ENERGY,
            device_class=device_class,
            unit=unit,
            state_class=SensorStateClass.TOTAL_INCREASING,
            precision=2,
            enabled=enabled,
        ),
        # Import minus export goes up and down.
        *_sensors(
            (f"{kind}_energy_net",),
            block=ENERGY,
            device_class=device_class,
            unit=unit,
            state_class=SensorStateClass.TOTAL,
            precision=2,
        ),
    )


SENSORS: tuple[ABBSensorDescription, ...] = (
    *_sensors(
        ("voltage_l1", "voltage_l2", "voltage_l3"),
        device_class=SensorDeviceClass.VOLTAGE,
        unit=UnitOfElectricPotential.VOLT,
        precision=1,
        enabled=True,
    ),
    *_sensors(
        ("voltage_l1_l2", "voltage_l2_l3", "voltage_l1_l3"),
        device_class=SensorDeviceClass.VOLTAGE,
        unit=UnitOfElectricPotential.VOLT,
        precision=1,
    ),
    *_sensors(
        ("current_l1", "current_l2", "current_l3"),
        device_class=SensorDeviceClass.CURRENT,
        unit=UnitOfElectricCurrent.AMPERE,
        precision=2,
        enabled=True,
    ),
    *_sensors(
        ("current_n",),
        device_class=SensorDeviceClass.CURRENT,
        unit=UnitOfElectricCurrent.AMPERE,
        precision=2,
    ),
    *_sensors(
        ("active_power", "active_power_l1", "active_power_l2", "active_power_l3"),
        device_class=SensorDeviceClass.POWER,
        unit=UnitOfPower.WATT,
        precision=0,
        enabled=True,
    ),
    *_sensors(
        (
            "reactive_power",
            "reactive_power_l1",
            "reactive_power_l2",
            "reactive_power_l3",
        ),
        device_class=SensorDeviceClass.REACTIVE_POWER,
        unit=UnitOfReactivePower.VOLT_AMPERE_REACTIVE,
        precision=0,
    ),
    *_sensors(
        (
            "apparent_power",
            "apparent_power_l1",
            "apparent_power_l2",
            "apparent_power_l3",
        ),
        device_class=SensorDeviceClass.APPARENT_POWER,
        unit=UnitOfApparentPower.VOLT_AMPERE,
        precision=0,
    ),
    *_sensors(
        ("frequency",),
        device_class=SensorDeviceClass.FREQUENCY,
        unit=UnitOfFrequency.HERTZ,
        precision=2,
        enabled=True,
    ),
    *_per_phase(
        "power_factor",
        device_class=SensorDeviceClass.POWER_FACTOR,
        precision=2,
        total_enabled=True,
    ),
    *_per_phase("phase_angle", unit=DEGREE, precision=1),
    *_per_phase("quadrant", state_class=None, precision=0),
    *_energies(
        "active", SensorDeviceClass.ENERGY, UnitOfEnergy.KILO_WATT_HOUR, enabled=True
    ),
    *_energies(
        "reactive",
        SensorDeviceClass.REACTIVE_ENERGY,
        UnitOfReactiveEnergy.KILO_VOLT_AMPERE_REACTIVE_HOUR,
        enabled=False,
    ),
    *_energies("apparent", None, KILO_VOLT_AMPERE_HOUR, enabled=False),
    *_sensors(
        (
            "active_energy_import_l1",
            "active_energy_import_l2",
            "active_energy_import_l3",
        ),
        block=PHASE_ENERGY,
        device_class=SensorDeviceClass.ENERGY,
        unit=UnitOfEnergy.KILO_WATT_HOUR,
        state_class=SensorStateClass.TOTAL_INCREASING,
        precision=2,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ABBConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the sensors this variant of the meter measures."""
    coordinator = entry.runtime_data
    # A phase may be dead during a restart, so sensors that exist stay.
    known = {
        entity.unique_id
        for entity in er.async_entries_for_config_entry(
            er.async_get(hass), entry.entry_id
        )
    }
    async_add_entities(
        ABBSensor(coordinator, description)
        for description in SENSORS
        if f"{coordinator.info.serial_number}_{description.key}" in known
        or all(coordinator.data.get(key) is not None for key in description.requires)
    )


class ABBSensor(CoordinatorEntity[ABBCoordinator], SensorEntity):
    """One measured value."""

    _attr_has_entity_name = True
    entity_description: ABBSensorDescription

    def __init__(
        self, coordinator: ABBCoordinator, description: ABBSensorDescription
    ) -> None:
        """Set up the sensor; the context tells the coordinator which block to read."""
        super().__init__(coordinator, context=description.block.name)
        self.entity_description = description
        info = coordinator.info
        self._attr_unique_id = f"{info.serial_number}_{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, info.serial_number)},
            manufacturer=MANUFACTURER,
            model=info.model,
            name=coordinator.config_entry.title,
            serial_number=info.serial_number,
            sw_version=info.firmware or None,
        )

    @property
    def native_value(self) -> float | None:
        """Return the last value read."""
        return self.coordinator.data.get(self.entity_description.key)
