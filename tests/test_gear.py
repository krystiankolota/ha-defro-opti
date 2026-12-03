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
        "id": 2800, "type": 11, "_label": "Zmiana biegu",
        "params": {"txtId": 6466, "access": False, "value": 15, "options": [
            {"txtId": 3861, "value": 0}, {"txtId": 81, "value": 1},
            {"txtId": 83, "value": 2}, {"txtId": 84, "value": 3},
        ]},
    }
    tiles = [
        {"id": 6047, "type": 6, "params": {"widget2": {"unit": 15, "txtId": 1911, "value": 1}}},
        {"id": 6048, "type": 6, "params": {"widget2": {"unit": 15, "txtId": 1910, "value": 2}}},
    ]
    calls = []

    async def write(*args, **kwargs):
        calls.append((args, kwargs))

    coordinator = SimpleNamespace(
        module="module", translations={}, last_update_success=True,
        data={"menus": {"MU": [gear], "MI": [], "MS": []}, "tiles": tiles},
        async_write=write, async_request_refresh=lambda: _noop(),
    )
    entities = await collect_gear_entities(coordinator)
    assert len(entities) == 1
    select = entities[0]
    assert select.available
    assert select.current_option == "83"
    await select.async_select_option("83")
    assert calls == [(( "MU", 2800, {"value": 2}), {"allow_gear_change": True})]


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


async def _record_call(calls, *args):
    calls.append(args)
