"""Writable numeric menu items."""

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.exceptions import HomeAssistantError

from .entity import DefroEntity, item_access, item_id, item_params, item_type, item_value


async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = hass.data[entry.domain][entry.entry_id]
    async_add_entities([
        MenuNumber(coordinator, tree, item, i)
        for tree in ("MU", "MI", "MS")
        for i, item in enumerate(coordinator.data["menus"].get(tree, []))
        if item_type(item) in (1, 106) and item_access(item)
    ])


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
