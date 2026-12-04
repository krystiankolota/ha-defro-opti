"""Shared coordinator-backed entity."""

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN


class DefroEntity(CoordinatorEntity):
    _attr_has_entity_name = True

    def __init__(self, coordinator, key, name, item=None):
        super().__init__(coordinator)
        self._init_item = item or {}
        self.key = str(key)
        self._tree = None
        self._item_id = None
        self._tile_index = None
        self._tile_id = None
        self._original_name = name
        # Replace only the full coordinator label, keeping any generated suffix.
        item_label = self._init_item.get("_label")
        leaf_label = self._init_item.get("_leaf_label")
        if (
            isinstance(name, str)
            and isinstance(item_label, str)
            and isinstance(leaf_label, str)
            and (name == item_label or name.startswith(f"{item_label} "))
        ):
            name = leaf_label + name[len(item_label):]
        self._attr_name = name
        self._attr_unique_id = f"{coordinator.module}_{self.key}"
        module_metadata = (coordinator.data or {}).get("module", {})
        if not isinstance(module_metadata, dict):
            module_metadata = {}
        controller = next(
            (tile for tile in (coordinator.data or {}).get("tiles", [])
             if item_type(tile) == 50),
            {},
        )
        controller_params = item_params(controller)
        controller_name = controller.get("controllerName", controller_params.get("controllerName"))
        controller_version = controller.get("version", controller_params.get("version"))
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, coordinator.module)},
            name="Defro Opti",
            manufacturer="Defro",
            model=str(controller_name or module_metadata.get("model", "Opti 400V")),
            sw_version=str(controller_version or module_metadata["sw_version"])
            if controller_version or module_metadata.get("sw_version") else None,
        )
        try:
            depth = int(self._init_item.get("_depth", 0))
        except (TypeError, ValueError):
            depth = 0
        if depth >= 2:
            self._attr_entity_registry_enabled_default = False

    @property
    def suggested_object_id(self) -> str | None:
        """Use the original name when Home Assistant generates an entity ID."""
        return self._original_name

    @property
    def current_item(self):
        data = self.coordinator.data or {}
        tree = getattr(self, "_tree", None)
        if tree is not None:
            for candidate in data.get("menus", {}).get(tree, []):
                if str(item_id(candidate)) == str(getattr(self, "_item_id", None)):
                    return candidate
            return None
        tile_id = getattr(self, "_tile_id", None)
        if tile_id is not None:
            return next((candidate for candidate in data.get("tiles", [])
                         if str(item_id(candidate)) == str(tile_id)), None)
        tile_index = getattr(self, "_tile_index", None)
        if tile_index is not None:
            tiles = data.get("tiles", [])
            if tile_index < len(tiles):
                return tiles[tile_index]
            return None
        return getattr(self, "_init_item", None)

    @property
    def item(self):
        return self.current_item

    @property
    def available(self):
        return super().available and self.current_item is not None and (
            not getattr(self, "_requires_access", False) or item_access(self.current_item)
        )


def item_value(item):
    if not isinstance(item, dict):
        return None
    params = item.get("params")
    if isinstance(params, dict) and "value" in params:
        return params["value"]
    for key in ("value", "val", "currentValue"):
        if key in item:
            return item[key]
    return None


def item_id(item):
    """Return an item's stable identifier without treating zero as missing."""
    if not isinstance(item, dict):
        return None
    return item["id"] if "id" in item else item.get("ido")


def item_type(item):
    if not isinstance(item, dict):
        return -1
    try:
        return int(item.get("type"))
    except (TypeError, ValueError):
        return -1


def item_access(item):
    if not isinstance(item, dict):
        return False
    params = item.get("params")
    if isinstance(params, dict) and "access" in params:
        return params["access"] is True
    return item.get("access") is True


def item_params(item):
    if not isinstance(item, dict):
        return {}
    params = item.get("params", {})
    return params if isinstance(params, dict) else {}


def item_txt_id(item):
    """Return the item label ID; eModul value controls carry an unrelated params.txtId of 0."""
    if not isinstance(item, dict):
        return None
    return item["txtId"] if "txtId" in item else item_params(item).get("txtId")


def is_gear_change(tree, item):
    """Whether an item is the narrowly recognized MU gear selector."""
    return tree == "MU" and item_type(item) == 11 and str(item_txt_id(item)) == "6466"


def is_gear_duration(tree, item):
    """Whether an item is the accessible MI gear override duration."""
    return (
        tree == "MI" and item_type(item) == 106
        and str(item_txt_id(item)) == "6466" and item_access(item)
    )
