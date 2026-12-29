"""Control of heat pump water heaters (hOn appliance type "HW")."""

import logging
from typing import Any

from homeassistant.components.water_heater import (
    STATE_ECO,
    STATE_ELECTRIC,
    WaterHeaterEntity,
    WaterHeaterEntityFeature,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    ATTR_TEMPERATURE,
    PRECISION_WHOLE,
    STATE_OFF,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity import EntityDescription
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from pyhon.appliance import HonAppliance
from pyhon.commands import HonCommand
from pyhon.exceptions import ApiError
from pyhon.parameter.range import HonParameterRange

from .const import DOMAIN, HW_MODE
from .entity import HonEntity

_LOGGER = logging.getLogger(__name__)

STATE_AUTO = "auto"
STATE_VACATION = "vacation"

# hOn program name -> Home Assistant operation mode
OPERATION_MODES: dict[str, str] = {
    "auto": STATE_AUTO,
    "eco": STATE_ECO,
    "elec": STATE_ELECTRIC,
    "vac": STATE_VACATION,
}

WATER_HEATERS: dict[str, tuple[EntityDescription, ...]] = {
    "HW": (
        EntityDescription(
            key="startProgram",
            name="Water Heater",
            icon="mdi:water-boiler",
            translation_key="water_heater",
        ),
    ),
}


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    entities = []
    for device in hass.data[DOMAIN][entry.unique_id]["hon"].appliances:
        for description in WATER_HEATERS.get(device.appliance_type, ()):
            if description.key not in device.commands:
                continue
            entities.append(HonWaterHeaterEntity(hass, entry, device, description))
    async_add_entities(entities)


class HonWaterHeaterEntity(HonEntity, WaterHeaterEntity):
    """A heat pump water heater.

    The "settings" command must never be sent as a whole: it also carries the eco
    schedule, the silent hours and the vacation dates, and would overwrite them.
    """

    _attr_temperature_unit = UnitOfTemperature.CELSIUS
    # The heater takes whole degrees, but reports a target of 53 as 52.8
    _attr_precision = PRECISION_WHOLE
    _attr_supported_features = (
        WaterHeaterEntityFeature.TARGET_TEMPERATURE
        | WaterHeaterEntityFeature.OPERATION_MODE
        | WaterHeaterEntityFeature.ON_OFF
    )

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        device: HonAppliance,
        description: EntityDescription,
    ) -> None:
        programs = device.commands["startProgram"].categories
        # Vacation is only shown: the heater ignores it without start and end dates
        self._attr_operation_list = [STATE_OFF] + [
            mode
            for program, mode in OPERATION_MODES.items()
            if program in programs and mode != STATE_VACATION
        ]
        for program in programs.values():
            temperature = program.parameters.get("tempSel")
            if isinstance(temperature, HonParameterRange):
                self._attr_min_temp = temperature.min
                self._attr_max_temp = temperature.max
                self._attr_target_temperature_step = temperature.step
                break
        super().__init__(hass, entry, device, description)  # type: ignore[arg-type]

    @property
    def available(self) -> bool:
        """Return True if entity is available."""
        return super().available and self._device.connection

    @callback
    def _handle_coordinator_update(self, update: bool = True) -> None:
        self._attr_current_temperature = self._number("temp")
        self._attr_target_temperature = self._number("tempSel")
        self._attr_current_operation = self._operation()
        if update:
            self.async_write_ha_state()

    def _number(self, key: str) -> float | None:
        try:
            return float(self._device.get(key))
        except (TypeError, ValueError):
            return None

    def _is_off(self) -> bool:
        return self._number("onOffStatus") == 0

    def _program(self) -> str | None:
        """Name of the program the heater reports to be in."""
        mode = self._number("machMode")
        return None if mode is None else HW_MODE.get(int(mode))

    def _operation(self) -> str | None:
        if self._is_off():
            return STATE_OFF
        return OPERATION_MODES.get(self._program() or "")

    async def async_set_temperature(self, **kwargs: Any) -> None:
        """Set the target temperature, optionally along with the operation mode."""
        temperature = kwargs.get(ATTR_TEMPERATURE)
        if temperature is None:
            return
        # A program start is the only way to set it, which also switches the heater on
        if self._is_off():
            raise HomeAssistantError(
                "Switch the water heater on before setting its temperature"
            )
        if self._program() == "vac":
            raise HomeAssistantError(
                "The temperature can't be set while the water heater is on vacation"
            )
        await self._start_program(self._program(), temperature)

    async def async_set_operation_mode(self, operation_mode: str) -> None:
        """Set the operation mode, which also switches the heater on."""
        if operation_mode == STATE_OFF:
            await self.async_turn_off()
            return
        program = next(k for k, v in OPERATION_MODES.items() if v == operation_mode)
        await self._start_program(program, self._attr_target_temperature)

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Switch the heater on in the mode it was in."""
        program = self._program()
        if program == "vac":
            program = "auto"
        await self._start_program(program, self._attr_target_temperature)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Switch the heater off.

        There is no stop program, so the power setting is sent on its own, the way
        the hOn app does it.
        """
        settings = self._device.commands.get("settings")
        if settings is None or "onOffStatus" not in settings.parameters:
            raise HomeAssistantError("The water heater can't be switched off remotely")
        if not await settings.api.send_command(
            self._device, "setParameters", {"onOffStatus": "0"}, {}
        ):
            raise HomeAssistantError("hOn didn't accept the command")
        if power := self._device.attributes.get("parameters", {}).get("onOffStatus"):
            power.update("0", shield=True)
        self.coordinator.async_set_updated_data({})

    async def _start_program(
        self, program: str | None, temperature: float | None
    ) -> None:
        """Start a program. Mode and target temperature are always sent together."""
        start = self._device.commands["startProgram"]
        if program not in start.categories or temperature is None:
            raise HomeAssistantError(
                "The water heater reports no known mode or target temperature"
            )
        start.category = program
        command: HonCommand = self._device.commands["startProgram"]
        # pyhOn restores the last command into whichever program is listed first, so
        # that "auto" can be left with the mode number of "eco"
        for key in ("machMode", "onOffStatus"):
            command.parameters[key].reset()
        target = command.parameters["tempSel"]
        if isinstance(target, HonParameterRange):
            target.value = min(max(round(temperature), target.min), target.max)
        try:
            sent = await command.send()
        except ApiError as error:
            raise HomeAssistantError("hOn didn't accept the command") from error
        if not sent:
            raise HomeAssistantError("hOn didn't accept the command")
        self.coordinator.async_set_updated_data({})
