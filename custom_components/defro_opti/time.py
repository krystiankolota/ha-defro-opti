"""Native time controls for shared boundaries in weekly schedules."""

from datetime import time

from homeassistant.components.time import TimeEntity
from homeassistant.exceptions import HomeAssistantError

from .schedule import ScheduleEntity, schedule_days


async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = hass.data[entry.domain][entry.entry_id]
    async_add_entities([
        ScheduleBoundary(coordinator, item, schedule, index)
        for item, schedule in schedule_days(coordinator)
        for index in range(len(schedule.rows) - 1)
    ])


class ScheduleBoundary(ScheduleEntity, TimeEntity):
    def __init__(self, coordinator, item, schedule, index):
        super().__init__(
            coordinator, item, schedule, index, f"boundary_{index}",
            f"Period {index + 1} end / Period {index + 2} start",
        )

    @property
    def native_value(self):
        schedule = self.schedule
        if schedule is not None:
            return time(*divmod(schedule.rows[self._index]["end"], 60))
        return None

    async def async_set_value(self, value):
        if not isinstance(value, time) or value.second or value.microsecond or value.tzinfo is not None:
            raise HomeAssistantError("Choose a local schedule time without seconds")
        await self._async_change(None, value.hour * 60 + value.minute)
