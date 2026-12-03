"""Writable numeric menu items."""

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.exceptions import HomeAssistantError

from .entity import DefroEntity, item_access, item_id, item_params, item_type, item_value
from .schedule import ScheduleEntity, VALUE_FIELDS, column_label, schedule_days


async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = hass.data[entry.domain][entry.entry_id]
    entities = [
        MenuNumber(coordinator, tree, item, i)
        for tree in ("MU", "MI", "MS")
        for i, item in enumerate(coordinator.data["menus"].get(tree, []))
        if item_type(item) in (1, 106) and item_access(item)
    ]
    entities.extend(
        ScheduleNumber(coordinator, item, schedule, index, column)
        for item, schedule in schedule_days(coordinator)
        for index in range(len(schedule.rows))
        for column in range(len(schedule.columns))
    )
    async_add_entities(entities)


class MenuNumber(DefroEntity, NumberEntity):
    def __init__(self, coordinator, tree, item, index):
        self.tree = tree
        self._requires_access = True
        params = item_params(item)
        try:
            scaled = int(params.get("format", item.get("format", 0))) == 2
        except (TypeError, ValueError):
            scaled = False
        self.scale = 10 if scaled else 1
        self.params = params
        key = f"{tree}_{item_id(item) if item_id(item) is not None else f'number_{index}'}"
        super().__init__(coordinator, key, item.get("_label", item.get("name", "Setting")), item)
        self._tree, self._item_id = tree, item_id(item)
        self._attr_native_min_value = float(params.get("min", item.get("min", 0))) / self.scale
        self._attr_native_max_value = float(params.get("max", item.get("max", 100))) / self.scale
        self._attr_native_step = float(params.get("jump", params.get("step", 1))) / self.scale
        self._attr_mode = NumberMode.BOX

    @property
    def native_value(self):
        try:
            return float(item_value(self.item)) / self.scale
        except (TypeError, ValueError):
            return None

    async def async_set_native_value(self, value):
        current = self.current_item
        if current is None or not item_access(current):
            raise HomeAssistantError("Control is unavailable")
        try:
            wire = round(float(value) * self.scale) if self.scale != 1 else int(value)
        except (ValueError, TypeError, OverflowError) as err:
            raise HomeAssistantError("Invalid numeric value") from err
        await self.coordinator.async_write(
            self.tree, item_id(current),
            {"value": wire},
        )
        await self.coordinator.async_request_refresh()


class ScheduleNumber(ScheduleEntity, NumberEntity):
    _attr_mode = NumberMode.BOX

    def __init__(self, coordinator, item, schedule, index, column):
        self._column = column
        self._initial_limits = schedule.columns[column]
        label = column_label(coordinator, self._initial_limits, column)
        super().__init__(
            coordinator, item, schedule, index,
            f"row_{index}_column_{column}", f"Period {index + 1} {label}",
        )

    @property
    def _limits(self):
        schedule = self.schedule
        return schedule.columns[self._column] if schedule is not None else self._initial_limits

    @property
    def native_min_value(self):
        return self._limits.minimum

    @property
    def native_max_value(self):
        return self._limits.maximum

    @property
    def native_step(self):
        return self._limits.step

    @property
    def native_value(self):
        schedule = self.schedule
        if schedule is not None:
            return schedule.rows[self._index][VALUE_FIELDS[self._column]]
        return None

    async def async_set_native_value(self, value):
        await self._async_change(self._column, value)
