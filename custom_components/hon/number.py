from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.number import (
    NumberEntity,
    NumberEntityDescription,
    NumberDeviceClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfTime, UnitOfTemperature
from homeassistant.core import callback
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.core import HomeAssistant
from pyhon.appliance import HonAppliance
from pyhon.parameter.range import HonParameterRange
from pyhon.typedefs import Parameter

from .const import DOMAIN
from .entity import HonEntity
from .util import (
    oven_grills_by_level,
    oven_runs_program,
    start_heat_pump_water_heater,
    unique_entities,
)


@dataclass(frozen=True)
class HonConfigNumberEntityDescription(NumberEntityDescription):
    entity_category: EntityCategory = EntityCategory.CONFIG


@dataclass(frozen=True)
class HonNumberEntityDescription(NumberEntityDescription):
    send_key_only: bool = False


@dataclass(frozen=True)
class HonHeatPumpWaterHeaterNumberEntityDescription(HonNumberEntityDescription):
    pass


@dataclass(frozen=True)
class HonOvenNumberEntityDescription(NumberEntityDescription):
    # (attribute, value): unavailable while the oven reports another value
    unavailable_unless: tuple[str, int] | None = None


NUMBERS: dict[str, tuple[NumberEntityDescription, ...]] = {
    "WM": (
        HonConfigNumberEntityDescription(
            key="startProgram.delayTime",
            name="Delay Time",
            icon="mdi:timer-plus",
            native_unit_of_measurement=UnitOfTime.MINUTES,
            translation_key="delay_time",
        ),
        HonConfigNumberEntityDescription(
            key="startProgram.rinseIterations",
            name="Rinse Iterations",
            icon="mdi:rotate-right",
            translation_key="rinse_iterations",
        ),
        HonConfigNumberEntityDescription(
            key="startProgram.mainWashTime",
            name="Main Wash Time",
            icon="mdi:clock-start",
            native_unit_of_measurement=UnitOfTime.MINUTES,
            translation_key="wash_time",
        ),
        HonConfigNumberEntityDescription(
            key="startProgram.waterHard",
            name="Water hard",
            icon="mdi:water",
            translation_key="water_hard",
        ),
        HonNumberEntityDescription(
            key="settings.waterHard",
            name="Water hard",
            icon="mdi:water",
            translation_key="water_hard",
        ),
        HonConfigNumberEntityDescription(
            key="startProgram.lang",
            name="lang",
        ),
    ),
    "TD": (
        HonConfigNumberEntityDescription(
            key="startProgram.delayTime",
            name="Delay time",
            icon="mdi:timer-plus",
            native_unit_of_measurement=UnitOfTime.MINUTES,
            translation_key="delay_time",
        ),
        HonConfigNumberEntityDescription(
            key="startProgram.tempLevel",
            name="Temperature level",
            icon="mdi:thermometer",
            translation_key="tumbledryertemplevel",
        ),
        HonConfigNumberEntityDescription(
            key="startProgram.dryTime",
            name="Dry Time",
            translation_key="dry_time",
        ),
    ),
    "OV": (
        HonConfigNumberEntityDescription(
            key="startProgram.delayTime",
            name="Delay time",
            icon="mdi:timer-plus",
            native_unit_of_measurement=UnitOfTime.MINUTES,
            translation_key="delay_time",
        ),
        HonOvenNumberEntityDescription(
            key="startProgram.tempSel",
            name="Target Temperature",
            icon="mdi:thermometer",
            native_unit_of_measurement=UnitOfTemperature.CELSIUS,
            translation_key="target_temperature",
        ),
        HonOvenNumberEntityDescription(
            key="startProgram.prTime",
            name="Program Duration",
            icon="mdi:timelapse",
            native_unit_of_measurement=UnitOfTime.MINUTES,
            translation_key="program_duration",
        ),
        HonOvenNumberEntityDescription(
            key="settings.tempSelEmployedProbe1",
            name="Probe Target Temperature",
            icon="mdi:thermometer-plus",
            native_unit_of_measurement=UnitOfTemperature.CELSIUS,
            translation_key="probe_target_temperature",
            unavailable_unless=("connectionStatusEmployedProbe1", 1),
        ),
    ),
    "IH": (
        HonConfigNumberEntityDescription(
            key="startProgram.temp",
            name="Temperature",
            icon="mdi:thermometer",
            translation_key="temperature",
        ),
        HonConfigNumberEntityDescription(
            key="startProgram.powerManagement",
            name="Power Management",
            icon="mdi:timelapse",
            translation_key="power_management",
        ),
    ),
    "DW": (
        HonConfigNumberEntityDescription(
            key="startProgram.delayTime",
            name="Delay time",
            icon="mdi:timer-plus",
            native_unit_of_measurement=UnitOfTime.MINUTES,
            translation_key="delay_time",
        ),
        HonConfigNumberEntityDescription(
            key="startProgram.waterHard",
            name="Water hard",
            icon="mdi:water",
            translation_key="water_hard",
        ),
        HonNumberEntityDescription(
            key="settings.waterHard",
            name="Water hard",
            icon="mdi:water",
            translation_key="water_hard",
        ),
    ),
    "AC": (
        HonNumberEntityDescription(
            key="settings.tempSel",
            name="Target Temperature",
            icon="mdi:thermometer",
            native_unit_of_measurement=UnitOfTemperature.CELSIUS,
            translation_key="target_temperature",
        ),
    ),
    "REF": (
        HonNumberEntityDescription(
            key="settings.tempSelZ1",
            name="Fridge Temperature",
            icon="mdi:thermometer",
            native_unit_of_measurement=UnitOfTemperature.CELSIUS,
            translation_key="fridge_temp_sel",
        ),
        HonNumberEntityDescription(
            key="settings.tempSelZ2",
            name="Freezer Temperature",
            icon="mdi:thermometer",
            native_unit_of_measurement=UnitOfTemperature.CELSIUS,
            translation_key="freezer_temp_sel",
        ),
        HonNumberEntityDescription(
            key="settings.tempSelZ3",
            name="MyZone Temperature",
            icon="mdi:thermometer",
            native_unit_of_measurement=UnitOfTemperature.CELSIUS,
            translation_key="my_zone_temp_sel",
        ),
    ),
    "AP": (
        HonNumberEntityDescription(
            key="settings.aromaTimeOn",
            name="Aroma Time On",
            icon="mdi:scent",
            native_unit_of_measurement=UnitOfTime.SECONDS,
            translation_key="aroma_time_on",
        ),
        HonNumberEntityDescription(
            key="settings.aromaTimeOff",
            name="Aroma Time Off",
            icon="mdi:scent-off",
            native_unit_of_measurement=UnitOfTime.SECONDS,
            translation_key="aroma_time_off",
        ),
        HonNumberEntityDescription(
            key="settings.pollenLevel",
            name="Pollen Level",
            icon="mdi:flower-pollen",
            translation_key="pollen_level",
        ),
    ),
    "WH": (
        HonNumberEntityDescription(
            key="settings.tempSel",
            name="Target Temperature",
            icon="mdi:thermometer",
            device_class=NumberDeviceClass.TEMPERATURE,
            native_unit_of_measurement=UnitOfTemperature.CELSIUS,
            translation_key="target_temperature",
            send_key_only=True,
        ),
    ),
    "HW": (
        HonHeatPumpWaterHeaterNumberEntityDescription(
            key="startProgram.tempSel",
            name="Target Temperature",
            icon="mdi:thermometer",
            device_class=NumberDeviceClass.TEMPERATURE,
            native_unit_of_measurement=UnitOfTemperature.CELSIUS,
            translation_key="target_temperature",
        ),
    ),
}

NUMBERS["WD"] = unique_entities(NUMBERS["WM"], NUMBERS["TD"])


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    entities = []
    entity: HonNumberEntity | HonConfigNumberEntity | HonOvenNumberEntity
    for device in hass.data[DOMAIN][entry.unique_id]["hon"].appliances:
        for description in NUMBERS.get(device.appliance_type, []):
            if description.key not in device.available_settings:
                continue
            if isinstance(description, HonHeatPumpWaterHeaterNumberEntityDescription):
                entity = HonHeatPumpWaterHeaterNumberEntity(
                    hass, entry, device, description
                )
            elif isinstance(description, HonNumberEntityDescription):
                entity = HonNumberEntity(hass, entry, device, description)
            elif isinstance(description, HonConfigNumberEntityDescription):
                entity = HonConfigNumberEntity(hass, entry, device, description)
            elif isinstance(description, HonOvenNumberEntityDescription):
                entity = HonOvenNumberEntity(hass, entry, device, description)
            else:
                continue
            entities.append(entity)
    async_add_entities(entities)


class HonNumberEntity(HonEntity, NumberEntity):
    entity_description: HonNumberEntityDescription

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        device: HonAppliance,
        description: HonNumberEntityDescription,
    ) -> None:
        super().__init__(hass, entry, device, description)

        self._data = device.settings[description.key]
        if isinstance(self._data, HonParameterRange):
            self._attr_native_max_value = self._data.max
            self._attr_native_min_value = self._data.min
            self._attr_native_step = self._data.step

    @property
    def native_value(self) -> float | None:
        if value := self._device.get(self.entity_description.key.split(".")[-1]):
            return float(value)
        return None

    async def async_set_native_value(self, value: float) -> None:
        setting = self._device.settings[self.entity_description.key]
        if isinstance(setting, HonParameterRange):
            setting.value = value
        command, parameter = self.entity_description.key.split(".")
        if command == "settings":
            await self._device.commands[command].send_specific([parameter])
        else:
            await self._device.commands[command].send()
            self._device.sync_command(command, "settings")
        self.coordinator.async_set_updated_data({})

    @callback
    def _handle_coordinator_update(self, update: bool = True) -> None:
        setting = self._device.settings[self.entity_description.key]
        if isinstance(setting, HonParameterRange):
            self._attr_native_max_value = setting.max
            self._attr_native_min_value = setting.min
            self._attr_native_step = setting.step
        self._attr_native_value = self.native_value
        if update:
            self.schedule_update_ha_state()

    @property
    def available(self) -> bool:
        """Return True if entity is available."""
        return (
            super().available
            and int(self._device.get("remoteCtrValid", 1)) == 1
            and self._device.connection
        )


class HonHeatPumpWaterHeaterNumberEntity(HonNumberEntity):
    """The target temperature of a heat pump water heater."""

    @property
    def native_value(self) -> float | None:
        # The heater reports 47.8 for a target of 48
        value = super().native_value
        return None if value is None else float(round(value))

    async def async_set_native_value(self, value: float) -> None:
        await start_heat_pump_water_heater(self._device, temperature=value)
        self.coordinator.async_set_updated_data({})

    @property
    def available(self) -> bool:
        # Sending a temperature would switch a heater on that is off
        return super().available and self._device.get("onOffStatus") == 1


class HonConfigNumberEntity(HonEntity, NumberEntity):
    entity_description: HonConfigNumberEntityDescription

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        device: HonAppliance,
        description: HonConfigNumberEntityDescription,
    ) -> None:
        super().__init__(hass, entry, device, description)

        self._data = device.settings[description.key]
        if isinstance(self._data, HonParameterRange):
            self._attr_native_max_value = self._data.max
            self._attr_native_min_value = self._data.min
            self._attr_native_step = self._data.step

    @property
    def native_value(self) -> float | None:
        if (value := self._device.settings[self.entity_description.key].value) != "":
            return float(value)
        return None

    async def async_set_native_value(self, value: float) -> None:
        setting = self._device.settings[self.entity_description.key]
        if isinstance(setting, HonParameterRange):
            setting.value = value
        self.coordinator.async_set_updated_data({})

    @property
    def available(self) -> bool:
        """Return True if entity is available."""
        return super(NumberEntity, self).available

    @callback
    def _handle_coordinator_update(self, update: bool = True) -> None:
        setting = self._device.settings[self.entity_description.key]
        if isinstance(setting, HonParameterRange):
            self._attr_native_max_value = setting.max
            self._attr_native_min_value = setting.min
            self._attr_native_step = setting.step
        self._attr_native_value = self.native_value
        if update:
            self.schedule_update_ha_state()


class HonOvenNumberEntity(HonEntity, NumberEntity):
    """Sets the next start, or the running program while the oven cooks.

    The oven counts a new duration from the moment it gets it. The number is the
    whole cooking time, so the minutes already cooked are taken off.
    """

    entity_description: HonOvenNumberEntityDescription
    _cooked = 0.0
    # shortcut: lost when Home Assistant restarts while the oven cooks, then the
    # duration counts from its last change; restore it if someone needs that
    _cooked_before_change = 0.0
    # The time left from before a start or a change, until the oven reports a new one
    _old_time_left: float | None = None

    @property
    def _parameter(self) -> str:
        return self.entity_description.key.split(".")[-1]

    @property
    def _setting(self) -> Parameter | None:
        command = "settings" if oven_runs_program(self._device) else "startProgram"
        return self._device.settings.get(f"{command}.{self._parameter}")

    def _count_cooked_minutes(self) -> None:
        time_left = self._device.get("remainingTimeMM", 0)
        if not oven_runs_program(self._device):
            self._old_time_left = time_left
            self._cooked = 0
            if self._device.connection:  # it may still cook while offline
                self._cooked_before_change = 0
            return
        self._cooked = self._cooked_before_change
        if time_left != self._old_time_left:
            self._old_time_left = None
            self._cooked += max(0, self._device.get("prTime", 0) - time_left)

    @callback
    def _handle_coordinator_update(self, update: bool = True) -> None:
        if self._parameter == "prTime":
            self._count_cooked_minutes()
        if self._parameter == "tempSel":
            self._attr_native_unit_of_measurement = (
                None
                if oven_grills_by_level(self._device)
                else self.entity_description.native_unit_of_measurement
            )
        setting = self._setting
        if isinstance(setting, HonParameterRange):
            self._attr_native_max_value = self._cooked + setting.max
            self._attr_native_min_value = self._cooked + setting.min
            self._attr_native_step = setting.step
        if oven_runs_program(self._device):
            value: str | float = self._device.get(self._parameter, "")
            before = self._cooked_before_change
        else:
            value = setting.value if setting else ""
            before = 0
        self._attr_native_value = None if value == "" else before + float(value)
        if update:
            self.schedule_update_ha_state()

    async def async_set_native_value(self, value: float) -> None:
        setting = self._setting
        if isinstance(setting, HonParameterRange):
            setting.value = value - self._cooked
            if oven_runs_program(self._device):
                await self._change_running_program()
        self.coordinator.async_set_updated_data({})

    async def _change_running_program(self) -> None:
        before = self._cooked_before_change, self._old_time_left
        if self._parameter == "prTime":
            self._cooked_before_change = self._cooked
            self._old_time_left = self._device.get("remainingTimeMM", 0)
        try:
            await self._device.commands["settings"].send_specific([self._parameter])
        except Exception:
            self._cooked_before_change, self._old_time_left = before
            raise

    @property
    def available(self) -> bool:
        """Return True if entity is available."""
        needed = self.entity_description.unavailable_unless
        return (
            super().available
            and (needed is None or self._device.get(*needed) == needed[1])
            and (
                not oven_runs_program(self._device)
                or (
                    int(self._device.get("remoteCtrValid", 1)) == 1
                    # The settings take degrees, not the level of a running grill
                    and not (
                        self._parameter == "tempSel"
                        and oven_grills_by_level(self._device)
                    )
                )
            )
        )
