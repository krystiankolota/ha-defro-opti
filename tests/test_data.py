"""Pure data-shape and conversion tests."""
from types import SimpleNamespace
from unittest.mock import AsyncMock

from custom_components.defro_opti import coordinator as coordinator_module
from custom_components.defro_opti import sensor as sensor_module

import pytest


def test_menu_depth_and_parent_prefixed_label():
    items = [
        {"ido": 1, "name": "Root"},
        {"ido": 2, "parentId": 1, "name": "Child"},
        {"ido": 3, "parentId": 2, "name": "Leaf"},
    ]
    by_id = {str(item["ido"]): item for item in items}
    assert coordinator_module.menu_depth(items[2], by_id) == 2
    assert coordinator_module._label(items[2], by_id, {}) == "Root / Child / Leaf"


@pytest.mark.asyncio
async def test_menu_entity_displays_translated_leaf_without_changing_label_or_identity():
    from custom_components.defro_opti.entity import DefroEntity

    items = [
        {"ido": 1, "name": "Root", "parentId": 2},
        {"ido": 2},
        {"ido": 3, "parentId": 1, "txtId": 42},
    ]
    coordinator = object.__new__(coordinator_module.DefroCoordinator)
    coordinator.module = "module"
    coordinator.pin = None
    coordinator._translations_loaded = True
    coordinator.translations = {"42": "Supply / Return"}
    coordinator.api = SimpleNamespace(
        get_module=AsyncMock(return_value={"tiles": []}),
        get_menu=AsyncMock(side_effect=[[], items]),
        get_alarm_history=AsyncMock(return_value=[]),
    )
    coordinator.data = await coordinator._async_update_data()
    item = coordinator.data["menus"]["MI"][2]
    entity = DefroEntity(coordinator, "MI_3", item["_label"], item)

    assert entity.name == "Supply / Return"
    assert entity.suggested_object_id == "Root / Supply / Return"
    assert entity._attr_unique_id == "module_MI_3"
    assert item["_label"] == "Root / Supply / Return"
    assert item["_leaf_label"] == "Supply / Return"
    assert item["_depth"] == 2
    assert entity._attr_entity_registry_enabled_default is False


@pytest.mark.parametrize(("item", "name"), [
    ({"_label": "Supply / Return", "_leaf_label": "Supply / Return"}, "Supply / Return"),
    ({"_label": "Root / Supply", "_leaf_label": "Supply"}, "Root / Return"),
    ({"_label": "Root / Supply", "_leaf_label": "Supply"}, "Root / Supplyroom"),
])
def test_entity_name_preserves_slashes_without_a_full_hierarchy_match(item, name):
    from custom_components.defro_opti.entity import DefroEntity

    coordinator = SimpleNamespace(module="module", data={})
    entity = DefroEntity(coordinator, "MI_3", name, item)

    assert entity.name == name
    assert entity.suggested_object_id == name


def test_menu_parent_cycle_is_safe():
    items = [{"ido": "a", "parentId": "b"}, {"ido": "b", "parentId": "a"}]
    by_id = {item["ido"]: item for item in items}
    assert coordinator_module.menu_depth(items[0], by_id) == 2


def test_menu_items_accepts_wrapped_response_and_ignores_invalid_rows():
    assert coordinator_module._items({"items": [{"udid": "m"}, "bad"]}) == [{"udid": "m"}]
    assert coordinator_module._items(None) == []
    assert coordinator_module._items({"data": {"elements": [{"id": 5, "params": {"value": 2}}, "bad"]}}) == [
        {"id": 5, "params": {"value": 2}}
    ]


@pytest.mark.parametrize(("unit", "expected"), [
    (14, ("d", 1)), (15, (None, 1)), (16, ("s", 1)), (17, ("min", 1)),
])
def test_widget_units(unit, expected):
    assert sensor_module.WIDGET_UNITS[unit] == expected


def test_unit_15_gear_sensor_is_unitless_integer():
    item = {"id": 6048, "type": 6, "params": {
        "widget2": {"unit": 15, "value": "2", "txtId": 1910},
    }}
    sensor = object.__new__(sensor_module.TileSensor)
    sensor._init_item = item
    sensor._tile_id, sensor._tile_index = 6048, 0
    sensor.coordinator = type("Coordinator", (), {"data": {"tiles": [item]}})()
    sensor.widget_name, sensor.divisor, sensor.unit = "widget2", 1, None
    assert sensor.native_value == 2
    assert type(sensor.native_value) is int
    assert sensor.native_unit_of_measurement is None


def test_type_46_table_rows_are_defensive():
    item = {"params": {"colsDef": [{"txtId": "day"}, {"name": "status"}],
                       "rowsData": [[5, "ok"], {"day": 7}]}}
    headers, rows = sensor_module._table(item, {"day": "Dni"})
    assert headers == ["Dni", "status"]
    assert rows == [{"Dni": 5, "status": "ok"}, {"day": 7}]
    assert sensor_module._table({"params": {"colsDef": "bad", "rowsData": None}}, {}) == ([], [])


def test_zero_id_is_not_replaced_by_ido_and_filter_falls_back_to_first_integer():
    from custom_components.defro_opti.entity import DefroEntity, item_id
    from custom_components.defro_opti.sensor import FilterSensor

    assert item_id({"id": 0, "ido": 9}) == 0
    candidate = {"id": 0, "ido": 9, "params": {"rowsData": [["replaceable", 18]]}}
    coordinator = type("Coordinator", (), {
        "module": "m", "translations": {},
        "data": {"menus": {"MI": [candidate]}},
    })()
    entity = object.__new__(DefroEntity)
    entity.coordinator, entity._tree, entity._item_id = coordinator, "MI", 0
    entity._item = {"id": 0, "ido": 9}
    assert entity.item is candidate
    filtered = object.__new__(FilterSensor)
    filtered.coordinator, filtered._tree, filtered._item_id = coordinator, "MI", 0
    filtered._item = candidate
    assert filtered.native_value == 18


def test_filter_sensor_reads_nested_cell_under_numeric_header_and_preserves_table():
    item = {
        "id": 2816,
        "params": {
            "colsDef": [536968648],
            "rowsData": [[{"value": 70, "type": 0}]],
        },
    }
    filtered = object.__new__(sensor_module.FilterSensor)
    filtered.coordinator = type("Coordinator", (), {
        "translations": {}, "data": {"menus": {"MI": [item]}},
    })()
    filtered._tree, filtered._item_id = "MI", 2816

    assert filtered.item is item
    assert filtered.native_value == 70
    assert filtered.extra_state_attributes == {
        "headers": ["536968648"],
        "rows": [{"536968648": {"value": 70, "type": 0}}],
    }


@pytest.mark.parametrize("header", [536968648, {"name": "Days"}])
@pytest.mark.parametrize(("cell", "expected"), [
    ({"value": 0}, 0),
    ({"value": "12"}, 12),
    ({"value": True}, None),
    ({"value": 3.5}, None),
    ({"value": "not days"}, None),
    ({"value": None}, None),
    ({"type": 0}, None),
])
def test_filter_sensor_validates_nested_day_cells(header, cell, expected):
    item = {"id": 2816, "params": {"colsDef": [header], "rowsData": [[cell]]}}
    filtered = object.__new__(sensor_module.FilterSensor)
    filtered.coordinator = type("Coordinator", (), {
        "translations": {}, "data": {"menus": {"MI": [item]}},
    })()
    filtered._tree, filtered._item_id = "MI", 2816

    assert filtered.native_value == expected


def test_realistic_tile_visibility_and_two_widget_values():
    item = {
        "id": "tile", "type": 6, "visibility": True,
        "params": {"widget1": {"unit": 14, "value": 21, "txtId": "days"},
                   "widget2": {"unit": 16, "value": 7, "txtId": "seconds"}},
    }
    one = object.__new__(sensor_module.TileSensor)
    one._init_item, one.widget_name, one.divisor, one.unit = item, "widget1", 1, "d"
    one._tile_id, one._tile_index = "tile", 0
    one.coordinator = type("Coordinator", (), {"data": {"tiles": [item]}})()
    two = object.__new__(sensor_module.TileSensor)
    two._init_item, two.widget_name, two.divisor, two.unit = item, "widget2", 1, "s"
    two._tile_id, two._tile_index = "tile", 0
    two.coordinator = one.coordinator
    assert one.native_value == 21
    assert two.native_value == 7


def test_tile_sensor_resolves_reordered_live_tile_by_stable_id():
    sensor = object.__new__(sensor_module.TileSensor)
    sensor._tree = None
    sensor._item_id = None
    sensor._tile_id = "supply"
    sensor._tile_index = 0
    sensor._init_item = {"id": "supply", "params": {"value": 100}}
    sensor.coordinator = type("Coordinator", (), {
        "data": {"tiles": [{"id": "other", "params": {"value": 999}},
                           {"id": "supply", "params": {"value": 215}}]}
    })()
    sensor.widget_name = None
    sensor.divisor = 10
    assert sensor.native_value == 21.5


def test_temperature_tile_scales_tenths_and_widget_units():
    temperature = object.__new__(sensor_module.TileSensor)
    temperature._init_item = {"value": 213}
    temperature._tile_id = None
    temperature._tile_index = None
    temperature.coordinator = type("Coordinator", (), {"data": {}})()
    temperature.divisor = 10
    assert temperature.native_value == 21.3
    widget = object.__new__(sensor_module.TileSensor)
    widget._init_item = {"value": 12}
    widget._tile_id = None
    widget._tile_index = None
    widget.coordinator = type("Coordinator", (), {"data": {}})()
    widget.divisor = 1
    widget.unit = "d"
    assert widget.native_value == 12
    assert widget.native_unit_of_measurement == "d"


def test_nested_value_and_live_entity_refresh_are_used():
    from custom_components.defro_opti.entity import DefroEntity, item_value
    assert item_value({"value": 1, "params": {"value": 2}}) == 2
    coordinator = type("Coordinator", (), {
        "module": "m", "data": {"menus": {"MU": [{"id": "i", "params": {"value": 3}}]}}
    })()
    entity = object.__new__(DefroEntity)
    entity.coordinator = coordinator
    entity._tree, entity._item_id = "MU", "i"
    entity._init_item = {"id": "i", "params": {"value": 1}}
    assert item_value(entity.item) == 3
    coordinator.data["menus"]["MU"][0]["params"]["value"] = 4
    assert item_value(entity.item) == 4


def test_realistic_type_100_rows_and_type_6_widgets():
    from custom_components.defro_opti.sensor import ScheduleSensor
    schedule = object.__new__(ScheduleSensor)
    schedule._init_item = {"params": {"rows": [
        {"startTime": "08:00", "endTime": "09:00", "valueFirstColumn": 1, "valueSecondColumn": 2}
    ], "cols": ["Time", "Setting"]}}
    schedule.coordinator = type("Coordinator", (), {"data": {}})()
    schedule._tree = None
    schedule._tile_index = None
    attrs = schedule.extra_state_attributes
    assert attrs["rows"][0]["startTime"] == "08:00"
    assert attrs["headers"] == ["Time", "Setting"]


def test_alarm_count_handles_supported_wrappers():
    alarm = object.__new__(sensor_module.AlarmSensor)
    alarm.coordinator = type("Coordinator", (), {"data": {"alarms": {"history": [1, 2]}}})()
    assert alarm.native_value == 2


@pytest.mark.asyncio
async def test_secondary_menu_and_alarm_403_are_nonfatal():
    from custom_components.defro_opti.api import EmodulApiError, EmodulAuthError

    class Api:
        async def get_i18n(self, language):
            return {"translations": {}}

        async def get_module(self, module):
            return {"tiles": []}

        async def get_menu(self, module, tree, pin=None):
            if tree == "MS":
                raise EmodulAuthError("HTTP 403")
            return []

        async def get_alarm_history(self, module):
            raise EmodulApiError("HTTP 403")

    coordinator = object.__new__(coordinator_module.DefroCoordinator)
    coordinator.api, coordinator.module, coordinator.pin = Api(), "module", "1234"
    coordinator._translations_loaded = False
    coordinator.translations = {}
    coordinator.hass = type("Hass", (), {"config": type("Config", (), {"language": "en"})()})()
    result = await coordinator._async_update_data()
    assert result["menus"]["MS"] == []
    assert result["ms_error"] == "HTTP 403"
    assert result["alarms"] is None
    assert result["alarms_error"] == "HTTP 403"
    alarm = object.__new__(sensor_module.AlarmSensor)
    alarm.coordinator = type("Coordinator", (), {
        "data": result, "last_update_success": True,
    })()
    assert alarm.native_value is None
    assert alarm.available is False
