"""Boolean menu switches."""

from homeassistant.components.switch import SwitchEntity
from homeassistant.exceptions import HomeAssistantError

from .entity import DefroEntity, item_access, item_id, item_type, item_value


async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = hass.data[entry.domain][entry.entry_id]
    async_add_entities([
        MenuSwitch(coordinator, item, i)
        for i, item in enumerate(coordinator.data["menus"].get("MU", []))
        if item_type(item) == 10 and item_access(item)
    ] + [
        MenuSwitch(coordinator, item, i, tree)
        for tree in ("MI", "MS")
        for i, item in enumerate(coordinator.data["menus"].get(tree, []))
        if item_type(item) == 10 and item_access(item)
    ])


class MenuSwitch(DefroEntity, SwitchEntity):
    def __init__(self, coordinator, item, index, tree="MU"):
        self.tree = tree
        self._requires_access = True
        super().__init__(coordinator, f"{tree}_{item_id(item) if item_id(item) is not None else f'switch_{index}'}",
                         item.get("_label", item.get("name", "Switch")), item)
        self._tree, self._item_id = tree, item_id(item)

    @property
    def is_on(self):
        return str(item_value(self.item)) in ("1", "True", "true")

    async def _write(self, value):
        current = self.current_item
        if current is None or not item_access(current):
            raise HomeAssistantError("Control is unavailable")
        await self.coordinator.async_write(
            self.tree, item_id(current),
            {"value": value},
        )
        await self.coordinator.async_request_refresh()

    async def async_turn_on(self, **kwargs):
        await self._write(1)

    async def async_turn_off(self, **kwargs):
        await self._write(0)
