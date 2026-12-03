import asyncio
from types import SimpleNamespace

import pytest

from custom_components.defro_opti.select import async_setup_entry


async def collect_gear_entities(coordinator):
    entry = SimpleNamespace(domain="defro_opti", entry_id="test")
    hass = SimpleNamespace(data={entry.domain: {entry.entry_id: coordinator}})
    entities = []
    await async_setup_entry(hass, entry, entities.extend)
    return entities


@pytest.mark.asyncio
async def test_gear_change_is_available_reads_supply_tile_and_writes_value():
    gear = {
        "menuType": "MU", "type": 11, "id": 2800, "access": False, "txtId": 6466,
        "_label": "Zmiana biegu",
        "params": {"value": 225, "default": 1, "options": [
            {"txtId": 3861, "value": 0}, {"txtId": 81, "value": 1},
            {"txtId": 83, "value": 2}, {"txtId": 84, "value": 3},
        ]},
    }
    tiles = [
        {"id": 6047, "type": 6, "params": {"widget2": {"unit": 15, "txtId": 1911, "value": 1}}},
        {"id": 6048, "type": 6, "params": {"widget2": {"unit": 15, "txtId": 1910, "value": 2}}},
    ]
    calls = []

    async def write(*args):
        calls.append(args)

    coordinator = SimpleNamespace(
        module="module", translations={}, last_update_success=True,
        data={"menus": {"MU": [gear], "MI": [], "MS": []}, "tiles": tiles},
        async_set_gear=write, async_request_refresh=lambda: _noop(),
    )
    entities = await collect_gear_entities(coordinator)
    assert len(entities) == 1
    select = entities[0]
    assert select.available
    assert select.current_option == "83"
    await select.async_select_option("83")
    assert calls == [("MU", 2800, 2)]


async def _noop():
    return None


@pytest.mark.asyncio
async def test_other_access_false_select_is_not_created():
    coordinator = SimpleNamespace(
        module="module", translations={}, last_update_success=True,
        data={"menus": {"MU": [{
            "id": 1, "type": 11, "params": {"txtId": 99, "access": False,
                                               "options": [{"value": 1}]},
        }], "MI": [], "MS": []}, "tiles": []},
    )
    assert await collect_gear_entities(coordinator) == []


@pytest.mark.asyncio
async def test_supply_fan_in_widget1_is_used_and_no_fallback_to_exhaust():
    gear = {"id": 2800, "type": 11, "_label": "Zmiana biegu",
            "params": {"txtId": 6466, "access": False, "options": [{"value": 2}]}}
    coordinator = SimpleNamespace(
        module="module", translations={}, last_update_success=True,
        data={"menus": {"MU": [gear], "MI": [], "MS": []}, "tiles": [
            {"id": 1, "type": 6, "params": {"widget1": {
                "unit": 15, "txtId": 1910, "value": 2}}},
            {"id": 2, "type": 6, "params": {"widget2": {
                "unit": 15, "txtId": 1911, "value": 1}}},
        ]},
    )
    select, = await collect_gear_entities(coordinator)
    assert select.current_option == "2"


@pytest.mark.asyncio
async def test_gear_select_has_no_value_without_supply_fan_tile():
    gear = {"id": 2800, "type": 11, "_label": "Zmiana biegu",
            "params": {"txtId": 6466, "access": False, "options": [{"value": 2}]}}
    coordinator = SimpleNamespace(
        module="module", translations={}, last_update_success=True,
        data={"menus": {"MU": [gear], "MI": [], "MS": []}, "tiles": [
            {"id": 2, "type": 6, "params": {"widget2": {
                "unit": 15, "txtId": 1911, "value": 2}}},
        ]},
    )
    select, = await collect_gear_entities(coordinator)
    assert select.current_option is None


@pytest.mark.asyncio
async def test_only_exact_mu_type_11_string_txtid_gets_access_exception():
    from custom_components.defro_opti.coordinator import DefroCoordinator
    from homeassistant.exceptions import HomeAssistantError
    import asyncio

    rejected = {"id": 1, "type": 111, "params": {
        "txtId": 6466, "access": False, "options": [{"value": 1}]}}
    allowed = {"id": 2, "type": 11, "params": {
        "txtId": "6466", "access": False, "options": [{"value": 1}]}}
    coordinator = SimpleNamespace(
        module="module", translations={}, last_update_success=True,
        data={"menus": {"MU": [rejected, allowed], "MI": [], "MS": []}, "tiles": []},
    )
    entities = await collect_gear_entities(coordinator)
    assert len(entities) == 1
    assert entities[0]._item_id == 2

    writable = object.__new__(DefroCoordinator)
    writable.write_lock = asyncio.Lock()
    writable.last_update_success = True
    writable.module = "module"
    writable.data = {"menus": {"MU": [rejected, allowed]}}
    calls = []
    writable.api = SimpleNamespace(post_menu=lambda *args: _record_call(calls, *args))
    with pytest.raises(HomeAssistantError, match="unavailable"):
        await writable.async_write("MU", 1, {"value": 1}, allow_gear_change=True)
    await writable.async_write("MU", 2, {"value": 1}, allow_gear_change=True)
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_remaining_override_sensor_is_stable_across_tile_swap():
    from custom_components.defro_opti.sensor import GearOverrideRemainingSensor

    coordinator = SimpleNamespace(module="module", data={"tiles": [
        {"id": 7808, "type": 6, "params": {"widget2": {
            "unit": 17, "txtId": 6466, "value": 12}}},
    ]})
    sensor = GearOverrideRemainingSensor(coordinator)
    assert sensor.native_value == 12
    coordinator.data["tiles"] = []
    assert sensor.native_value == 0
    coordinator.data["tiles"] = [
        {"id": 7800, "type": 6, "params": {"widget1": {
            "unit": 17, "txtId": "6466", "value": 7}}},
    ]
    assert sensor.native_value == 7


@pytest.mark.asyncio
async def test_gear_override_widget_does_not_create_per_tile_sensor():
    from custom_components.defro_opti.sensor import async_setup_entry
    tile = {"id": 7808, "type": 6, "params": {"widget2": {
        "unit": 17, "txtId": 6466, "value": 12}}}
    coordinator = SimpleNamespace(
        module="module", translations={}, data={"tiles": [tile], "menus": {"MI": [], "MU": []}},
    )
    entry = SimpleNamespace(domain="defro_opti", entry_id="test")
    hass = SimpleNamespace(data={entry.domain: {entry.entry_id: coordinator}})
    entities = []
    await async_setup_entry(hass, entry, entities.extend)
    assert len([entity for entity in entities
                if getattr(entity, "widget_name", None) is not None]) == 0
    assert len([entity for entity in entities
                if getattr(entity, "key", None) == "gear_override_remaining"]) == 1


@pytest.mark.asyncio
async def test_gear_select_writes_duration_waits_then_gear_and_fallbacks_default():
    from custom_components.defro_opti.coordinator import DefroCoordinator

    coordinator = object.__new__(DefroCoordinator)
    coordinator.write_lock = asyncio.Lock()
    coordinator.last_update_success = True
    coordinator.module = "module"
    coordinator.data = {"menus": {
        "MI": [{"menuType": "MI", "type": 106, "id": 2803, "access": True,
                "txtId": 6466, "params": {"value": 225, "min": 0, "max": 240,
                "default": 240, "txtId": 0, "format": 17, "jump": 15}}],
        "MU": [{"menuType": "MU", "type": 11, "id": 2800, "access": False,
                "txtId": 6466, "params": {"value": 225, "default": 1, "options": [
                    {"txtId": 3861, "value": 0}, {"txtId": 81, "value": 1},
                    {"txtId": 83, "value": 2}, {"txtId": 84, "value": 3}]} }],
    }}
    events = []

    class Api:
        async def post_menu(self, module, tree, ido, payload):
            events.append(("write", tree, ido, payload))

    coordinator.api = Api()
    await coordinator.async_set_gear("MU", 2800, 2, sleep=lambda seconds: _record_sleep(events, seconds))
    assert events == [
        ("write", "MI", 2803, {"value": 225}), ("sleep", 5),
        ("write", "MU", 2800, {"value": 2}),
    ]


@pytest.mark.asyncio
async def test_live_gear_shapes_select_posts_duration_then_gear():
    from custom_components.defro_opti.coordinator import DefroCoordinator

    coordinator = object.__new__(DefroCoordinator)
    coordinator.write_lock = asyncio.Lock()
    coordinator.last_update_success = True
    coordinator.module = "module"
    coordinator.translations = {}
    coordinator.data = {"menus": {
        "MI": [{"menuType": "MI", "type": 106, "id": 2803, "access": True,
                "txtId": 6466, "params": {"value": 225, "min": 0, "max": 240,
                "default": 240, "txtId": 0, "format": 17, "jump": 15}}],
        "MU": [{"menuType": "MU", "type": 11, "id": 2800, "access": False,
                "txtId": 6466, "params": {"value": 225, "default": 1, "options": [
                    {"txtId": 3861, "value": 0}, {"txtId": 81, "value": 1},
                    {"txtId": 83, "value": 2}, {"txtId": 84, "value": 3}]}}],
        "MS": [],
    }, "tiles": [{"id": 6047, "type": 6, "params": {"widget2": {
        "unit": 15, "txtId": 1911, "value": 1}}}]}
    calls = []

    class Api:
        async def post_menu(self, module, tree, ido, payload):
            calls.append((tree, ido, payload))

    coordinator.api = Api()
    coordinator.async_request_refresh = lambda: _noop()
    entities = await collect_gear_entities(coordinator)
    select, = entities
    await select.async_select_option("81")
    assert calls == [("MI", 2803, {"value": 225}), ("MU", 2800, {"value": 1})]


@pytest.mark.asyncio
async def test_recent_duration_write_is_used_for_gear_and_updates_cached_value():
    from custom_components.defro_opti.coordinator import DefroCoordinator

    coordinator = object.__new__(DefroCoordinator)
    coordinator.write_lock = asyncio.Lock()
    coordinator.last_update_success = True
    coordinator.module = "module"
    duration = {"id": 2803, "type": 106, "txtId": 6466, "params": {
        "access": True, "value": 15, "min": 0, "max": 240, "jump": 15}}
    gear = {"id": 2800, "type": 11, "txtId": 6466, "params": {"access": False}}
    coordinator.data = {"menus": {"MI": [duration], "MU": [gear]}}
    calls = []

    class Api:
        async def post_menu(self, module, tree, ido, payload):
            calls.append((tree, ido, payload))

    coordinator.api = Api()
    await coordinator.async_write("MI", 2803, {"value": 45})
    assert duration["params"]["value"] == 45
    await coordinator.async_set_gear("MU", 2800, 2, sleep=lambda _seconds: _noop())
    assert calls == [
        ("MI", 2803, {"value": 45}),
        ("MI", 2803, {"value": 45}),
        ("MU", 2800, {"value": 2}),
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("age, remembered", [(121, 45), (0, 50)])
async def test_old_or_invalid_remembered_duration_falls_back_to_cached(monkeypatch, age, remembered):
    import custom_components.defro_opti.coordinator as coordinator_module
    from custom_components.defro_opti.coordinator import DefroCoordinator

    now = 1000
    monkeypatch.setattr(coordinator_module.time, "monotonic", lambda: now)
    coordinator = object.__new__(DefroCoordinator)
    coordinator.write_lock = asyncio.Lock()
    coordinator.last_update_success = True
    coordinator.module = "module"
    coordinator._gear_duration_write = {"value": remembered, "time": now - age}
    coordinator.data = {"menus": {
        "MI": [{"id": 2803, "type": 106, "txtId": 6466, "params": {
            "access": True, "value": 15, "min": 0, "max": 240, "jump": 15}}],
        "MU": [{"id": 2800, "type": 11, "txtId": 6466, "params": {"access": False}}],
    }}
    calls = []

    class Api:
        async def post_menu(self, module, tree, ido, payload):
            calls.append((tree, ido, payload))

    coordinator.api = Api()
    await coordinator.async_set_gear("MU", 2800, 2, sleep=lambda _seconds: _noop())
    assert calls[0] == ("MI", 2803, {"value": 15})


@pytest.mark.asyncio
async def test_gear_select_missing_duration_posts_nothing():
    from custom_components.defro_opti.coordinator import DefroCoordinator
    from homeassistant.exceptions import HomeAssistantError
    coordinator = object.__new__(DefroCoordinator)
    coordinator.write_lock = asyncio.Lock()
    coordinator.last_update_success = True
    coordinator.data = {"menus": {"MI": [], "MU": [
        {"id": 2800, "type": 11, "params": {"txtId": 6466, "access": False}},
    ]}}
    with pytest.raises(HomeAssistantError, match="duration"):
        await coordinator.async_set_gear("MU", 2800, 2, sleep=lambda _seconds: _noop())


@pytest.mark.asyncio
async def test_gear_second_write_failure_says_duration_already_took_effect():
    from custom_components.defro_opti.coordinator import DefroCoordinator
    from custom_components.defro_opti.api import EmodulApiError
    from homeassistant.exceptions import HomeAssistantError

    coordinator = object.__new__(DefroCoordinator)
    coordinator.write_lock = asyncio.Lock()
    coordinator.last_update_success = True
    coordinator.module = "module"
    coordinator.data = {"menus": {
        "MI": [{"id": 2803, "type": 106, "params": {
            "txtId": 6466, "access": True, "value": 15, "min": 0,
            "max": 240, "jump": 15}}],
        "MU": [{"id": 2800, "type": 11, "params": {
            "txtId": 6466, "access": False}}],
    }}
    calls = []

    class Api:
        async def post_menu(self, module, tree, ido, payload):
            calls.append((tree, ido))
            if tree == "MU":
                raise EmodulApiError("failed")

    coordinator.api = Api()
    with pytest.raises(HomeAssistantError, match="duration write already took effect"):
        await coordinator.async_set_gear("MU", 2800, 2, sleep=lambda _seconds: _noop())
    assert calls == [("MI", 2803), ("MU", 2800)]


async def _record_sleep(events, seconds):
    events.append(("sleep", seconds))


async def _record_call(calls, *args):
    calls.append(args)
