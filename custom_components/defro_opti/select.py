"""Writable option menu items."""

from homeassistant.components.select import SelectEntity

from .entity import DefroEntity, is_gear_change, item_access, item_id, item_params, item_type, item_value


async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = hass.data[entry.domain][entry.entry_id]
    async_add_entities([
        MenuSelect(coordinator, tree, item, i)
        for tree in ("MU", "MI", "MS")
        for i, item in enumerate(coordinator.data["menus"].get(tree, []))
        if item_type(item) in (11, 111, 112)
        and (item_access(item) or is_gear_change(tree, item))
        and _options(item)
    ])


def _options(item):
    params = item_params(item)
    options = params.get("options", item.get("options", []))
    return options if isinstance(options, list) else []


def _tile_gear(coordinator):
    tiles = (coordinator.data or {}).get("tiles", [])
    for tile in tiles:
        if item_type(tile) != 6:
            continue
        widgets = item_params(tile)
        for name in ("widget1", "widget2"):
            widget = widgets.get(name)
            if (isinstance(widget, dict) and str(widget.get("unit")) == "15"
                    and str(widget.get("txtId")) == "1910"):
                return widget.get("value")
    return None


class MenuSelect(DefroEntity, SelectEntity):
    def __init__(self, coordinator, tree, item, index):
        self.tree = tree
        self._gear_change = is_gear_change(tree, item)
        self._requires_access = not self._gear_change
        self.params = item_params(item)
        raw_options = _options(item)
        self.options_map = {}
        labels = []
        translations = coordinator.translations
        for option in raw_options:
            if isinstance(option, dict):
                value = option.get("value", option.get("id"))
                label_key = option.get("txtId", option.get("name", value))
                label = translations.get(str(label_key), str(label_key))
            else:
                value, label = option, str(option)
            label = str(label)
            if label in self.options_map:
                label = f"{label} ({value})"
            self.options_map[label] = value
            labels.append(str(label))
        self._attr_options = labels
        super().__init__(coordinator, f"{tree}_{item_id(item) if item_id(item) is not None else f'select_{index}'}",
                         item.get("_label", item.get("name", "Option")), item)
        self._tree, self._item_id = tree, item_id(item)

    @property
    def current_option(self):
        value = str(_tile_gear(self.coordinator) if self._gear_change else item_value(self.item))
        for label, option_value in self.options_map.items():
            if str(option_value) == value:
                return label
        return None

    async def async_select_option(self, option):
        from homeassistant.exceptions import HomeAssistantError
        current = self.current_item
        gear_change = getattr(self, "_gear_change", False)
        if current is None or (not gear_change and not item_access(current)):
            raise HomeAssistantError("Control is unavailable")
        if gear_change:
            await self.coordinator.async_set_gear(
                self.tree, item_id(current), self.options_map[option]
            )
        else:
            await self.coordinator.async_write(
                self.tree, item_id(current), {"value": self.options_map[option]}
            )
        await self.coordinator.async_request_refresh()
