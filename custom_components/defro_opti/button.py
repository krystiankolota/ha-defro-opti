"""Explicit menu commands and guarded fixed boost."""

import asyncio

from homeassistant.components.button import ButtonEntity
from homeassistant.exceptions import HomeAssistantError

from .api import EmodulApiError, EmodulAuthError
from .boost import SecondWriteError, async_fixed_boost, option_value
from .entity import DefroEntity, is_gear_change, item_access, item_id, item_params, item_type


async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = hass.data[entry.domain][entry.entry_id]
    buttons = [
        MenuButton(coordinator, tree, item, i)
        for tree in ("MU", "MI", "MS")
        for i, item in enumerate(coordinator.data["menus"].get(tree, []))
        if item_type(item) == 20 and item_access(item)
    ]
    buttons.append(FixedBoostButton(coordinator))
    async_add_entities(buttons)


class MenuButton(DefroEntity, ButtonEntity):
    def __init__(self, coordinator, tree, item, index):
        self.tree = tree
        self._requires_access = True
        super().__init__(coordinator, f"{tree}_{item_id(item) if item_id(item) is not None else index}",
                         item.get("_label", item.get("name", "Command")), item)
        self._tree, self._item_id = tree, item_id(item)

    async def async_press(self):
        current = self.current_item
        if current is None or not item_access(current):
            raise HomeAssistantError("Control is unavailable")
        try:
            command_type = item_params(current).get("type")
            try:
                command_type = int(command_type)
            except (TypeError, ValueError):
                pass
            await self.coordinator.async_write(
                self.tree, item_id(current),
                {"type": command_type, "value": {0: 2, 1: 1, 2: 3}.get(command_type, 1)},
            )
        except (EmodulAuthError, EmodulApiError) as err:
            raise HomeAssistantError(str(err)) from err
        await self.coordinator.async_request_refresh()


def _is_named(item, label):
    return any(str(item.get(key, "")).split(" / ")[-1] == label
               for key in ("_label", "name", "txtId"))


class FixedBoostButton(DefroEntity, ButtonEntity):
    def __init__(self, coordinator):
        super().__init__(coordinator, "fixed_boost", "Fixed Boost")

    def _targets(self):
        number, select, _, _ = self._targets_with_trees()
        return number, select

    def _targets_with_trees(self):
        numbers = [
            (tree, item) for tree in ("MU", "MI", "MS")
            for item in self.coordinator.data["menus"].get(tree, [])
            if item_type(item) in (1, 106) and item_access(item)
        ]
        selects = [
            (tree, item) for tree in ("MU", "MI", "MS")
            for item in self.coordinator.data["menus"].get(tree, [])
            if item_type(item) in (11, 111, 112)
            and (item_access(item) or is_gear_change(tree, item))
        ]
        number_pair = next(((tree, item) for tree, item in numbers
                            if _is_named(item, "Zmiana biegu")), (None, None))
        select_pair = next(((tree, item) for tree, item in selects
                            if _is_named(item, "Zmiana biegu")), (None, None))
        return number_pair[1], select_pair[1], number_pair[0], select_pair[0]

    @property
    def available(self):
        number, select = self._targets()
        if not number or not select:
            return False
        params = item_params(number)
        try:
            low = float(params.get("min", number.get("min", 15)))
            high = float(params.get("max", number.get("max", 15)))
            step = float(params.get("jump", params.get("step", 1)))
            fits = low <= 15 <= high and step > 0 and (15 - low) % step == 0
        except (TypeError, ValueError):
            fits = False
        return fits and option_value(select, self.coordinator.translations) is not None

    async def async_press(self):
        async with self.coordinator.write_lock:
            if not self.coordinator.last_update_success or not self.available:
                raise HomeAssistantError("Fixed boost controls are unavailable")
            try:
                await async_fixed_boost(
                    self.coordinator,
                    self._targets_with_trees,
                    asyncio.sleep,
                    self.coordinator.translations,
                )
            except SecondWriteError as err:
                raise HomeAssistantError(str(err)) from err
            except (EmodulAuthError, EmodulApiError) as err:
                raise HomeAssistantError(str(err)) from err
            except HomeAssistantError:
                raise
            except Exception as err:
                raise HomeAssistantError("Fixed boost sequence failed") from err
        await self.coordinator.async_request_refresh()
