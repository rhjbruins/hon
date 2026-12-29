"""Eco schedule of heat pump water heaters (hOn appliance type "HW")."""

import re

from homeassistant.components.text import TextEntity, TextEntityDescription
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .entity import HonEntity
from .util import set_heat_pump_water_heater

SLOTS = 3
EMPTY = "00:00"
_SLOT = re.compile(
    r"([01]?\d|2[0-3]):(00|15|30|45)\s*[-\u2013]\s*([01]?\d|2[0-3]):(00|15|30|45)"
)

TEXTS: dict[str, tuple[TextEntityDescription, ...]] = {
    "HW": (
        TextEntityDescription(
            key="ecoSchedule",
            name="Eco schedule",
            icon="mdi:calendar-clock",
            entity_category=EntityCategory.CONFIG,
            translation_key="eco_schedule",
        ),
    ),
}


def _slot_keys(period: int) -> list[tuple[str, str]]:
    """Start and end of each slot.

    Period 2 has the slots of every day. When the hOn app is set to different slots
    per day, period 2 has the chosen days and period 1 the others.
    """
    return [
        (f"opp{period}EcoStartTime{slot}", f"opp{period}EcoEndTime{slot}")
        for slot in range(1, SLOTS + 1)
    ]


def parse_schedule(text: str) -> list[tuple[str, str]]:
    """Read "00:00-06:00, 19:30-23:45" with the limits the hOn app has."""
    slots = []
    for part in filter(None, (part.strip() for part in text.split(","))):
        if (match := _SLOT.fullmatch(part)) is None:
            raise HomeAssistantError(
                f"{part} is not a time slot like 19:30-23:45, in steps of 15 minutes"
            )
        start = f"{match[1]:0>2}:{match[2]}"
        end = f"{match[3]:0>2}:{match[4]}"
        if end <= start:
            raise HomeAssistantError(
                f"{part} has to end after it starts. "
                "Use two slots for a time across midnight"
            )
        slots.append((start, end))
    if len(slots) > SLOTS:
        raise HomeAssistantError(f"The water heater has only {SLOTS} time slots")
    slots.sort()
    if any(later[0] < slot[1] for slot, later in zip(slots, slots[1:])):
        raise HomeAssistantError("The time slots overlap")
    return slots


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    entities = []
    for device in hass.data[DOMAIN][entry.unique_id]["hon"].appliances:
        for description in TEXTS.get(device.appliance_type, ()):
            if "settings" not in device.commands or any(
                device.get(key) is None for pair in _slot_keys(2) for key in pair
            ):
                continue
            entities.append(HonEcoScheduleEntity(hass, entry, device, description))
    async_add_entities(entities)


class HonEcoScheduleEntity(HonEntity, TextEntity):
    """The time slots in which the heater heats in eco mode."""

    @property
    def available(self) -> bool:
        """Return True if entity is available."""
        return super().available and self._device.connection

    def _slots(self, period: int) -> list[tuple[str, str]]:
        return [
            (str(self._device.get(start, EMPTY)), str(self._device.get(end, EMPTY)))
            for start, end in _slot_keys(period)
        ]

    @callback
    def _handle_coordinator_update(self, update: bool = True) -> None:
        self._attr_native_value = ", ".join(
            f"{start}-{end}"
            for start, end in sorted(self._slots(2))
            if (start, end) != (EMPTY, EMPTY)
        )
        if update:
            self.async_write_ha_state()

    async def async_set_value(self, value: str) -> None:
        """Change the time slots. The app only does so in eco mode too."""
        slots = parse_schedule(value)
        if self._device.get("onOffStatus") != 1 or self._device.get("machMode") != 2:
            raise HomeAssistantError(
                "Switch the water heater to eco before changing its eco schedule"
            )
        slots += [(EMPTY, EMPTY)] * (SLOTS - len(slots))
        # hOn takes the slots of both periods together
        values = {}
        for period, times in ((1, self._slots(1)), (2, slots)):
            for (start_key, end_key), (start, end) in zip(_slot_keys(period), times):
                values[start_key] = start
                values[end_key] = end
        values["operationName"] = "grSetEcoTime"
        await set_heat_pump_water_heater(self._device, values)
        self.coordinator.async_set_updated_data({})
