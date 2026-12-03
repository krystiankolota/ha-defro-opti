"""Write platform behavior with a fake coordinator and no network."""
import asyncio

import pytest
from homeassistant.exceptions import HomeAssistantError

from custom_components.defro_opti.api import EmodulAuthError
from custom_components.defro_opti.button import MenuButton
from custom_components.defro_opti.number import MenuNumber
from custom_components.defro_opti.select import MenuSelect
from custom_components.defro_opti.switch import MenuSwitch
from custom_components.defro_opti.coordinator import DefroCoordinator


class Coordinator:
    def __init__(self):
        self.calls, self.refreshes = [], 0

    async def async_write(self, tree, ido, payload):
        self.calls.append((tree, ido, payload))

    async def async_request_refresh(self):
        self.refreshes += 1
    data = {}


def entity(cls, **values):
    instance = object.__new__(cls)
    if "item" in values:
        values["item"].setdefault("access", True)
        values["_init_item"] = values.pop("item")
    for key, value in values.items():
        setattr(instance, key, value)
    instance._tree = getattr(instance, "tree", None)
    instance._item_id = instance._init_item.get("id", instance._init_item.get("ido"))
    instance.coordinator.data = {"menus": {instance._tree: [instance._init_item]}}
    return instance


@pytest.mark.asyncio
async def test_switch_number_select_button_payloads():
    coordinator = Coordinator()

    switch = entity(MenuSwitch, coordinator=coordinator, tree="MU",
                    item={"ido": "1", "type": 10})
    await switch._write(1)

    number = entity(MenuNumber, coordinator=coordinator, tree="MI",
                    item={"ido": "2", "type": 106}, scale=10)
    await number.async_set_native_value(21.3)

    select = entity(MenuSelect, coordinator=coordinator, tree="MU",
                    item={"ido": "3", "type": 111}, options_map={"Bieg 3": 3})
    await select.async_select_option("Bieg 3")

    button = entity(MenuButton, coordinator=coordinator, tree="MS",
                    item={"ido": "4", "type": 20}, confirm={"confirm": True})
    await button.async_press()

    assert coordinator.calls == [
        ("MU", "1", {"value": 1}),
        ("MI", "2", {"value": 213}),
        ("MU", "3", {"value": 3}),
        ("MS", "4", {"type": None, "value": 1}),
    ]
    assert coordinator.refreshes == 4


class FailingApi:
    async def post_menu(self, *args, **kwargs):
        raise EmodulAuthError("HTTP 403")


@pytest.mark.asyncio
async def test_coordinator_maps_write_403_to_home_assistant_error():
    coordinator = object.__new__(DefroCoordinator)
    coordinator.write_lock = asyncio.Lock()
    coordinator.last_update_success = True
    coordinator.api = FailingApi()
    coordinator.module = "module"
    coordinator.data = {"menus": {"MU": [{"id": "1", "access": True}]}}
    with pytest.raises(HomeAssistantError, match="403"):
        await coordinator.async_write("MU", "1", {"type": 10, "value": 1})


@pytest.mark.asyncio
async def test_revoked_access_rejects_write_before_api_call():
    coordinator = Coordinator()
    item = {"id": "1", "type": 10, "access": True}
    switch = entity(MenuSwitch, coordinator=coordinator, tree="MU", item=item)
    coordinator.data["menus"]["MU"][0]["access"] = False
    with pytest.raises(HomeAssistantError, match="Control is unavailable"):
        await switch._write(1)
    assert coordinator.calls == []


@pytest.mark.asyncio
async def test_only_gear_change_can_use_specific_access_false_write_path():
    coordinator = object.__new__(DefroCoordinator)
    coordinator.write_lock = asyncio.Lock()
    coordinator.last_update_success = True
    coordinator.module = "module"
    calls = []

    class Api:
        async def post_menu(self, *args):
            calls.append(args)

    coordinator.api = Api()
    gear = {"id": 2800, "type": 11, "params": {"txtId": 6466, "access": False}}
    other = {"id": 2801, "type": 11, "params": {"txtId": 6467, "access": False}}
    coordinator.data = {"menus": {"MU": [gear, other]}}
    await coordinator.async_write("MU", 2800, {"value": 2}, allow_gear_change=True)
    with pytest.raises(HomeAssistantError, match="Control is unavailable"):
        await coordinator.async_write("MU", 2801, {"value": 2}, allow_gear_change=True)
    assert calls == [("module", "MU", 2800, {"value": 2})]


@pytest.mark.asyncio
async def test_queued_write_rejects_access_revoked_while_waiting():
    coordinator = object.__new__(DefroCoordinator)
    coordinator.write_lock = asyncio.Lock()
    coordinator.last_update_success = True
    coordinator.api = type("Api", (), {
        "post_menu": pytest.fail,
    })()
    coordinator.module = "module"
    item = {"id": "1", "access": True}
    coordinator.data = {"menus": {"MU": [item]}}
    await coordinator.write_lock.acquire()
    task = asyncio.create_task(coordinator.async_write("MU", "1", {"value": 1}))
    await asyncio.sleep(0)
    item["access"] = False
    coordinator.write_lock.release()
    with pytest.raises(HomeAssistantError, match="Control is unavailable"):
        await task


@pytest.mark.asyncio
async def test_queued_write_rejects_when_coordinator_update_failed():
    coordinator = object.__new__(DefroCoordinator)
    coordinator.write_lock = asyncio.Lock()
    coordinator.last_update_success = True
    coordinator.api = type("Api", (), {
        "post_menu": pytest.fail,
    })()
    coordinator.module = "module"
    coordinator.data = {"menus": {"MU": [{"id": "1", "access": True}]}}
    await coordinator.write_lock.acquire()
    task = asyncio.create_task(coordinator.async_write("MU", "1", {"value": 1}))
    await asyncio.sleep(0)
    coordinator.last_update_success = False
    coordinator.write_lock.release()
    with pytest.raises(HomeAssistantError, match="Coordinator data is unavailable"):
        await task


@pytest.mark.asyncio
async def test_post_menu_includes_service_pin_for_ms():
    coordinator = object.__new__(DefroCoordinator)
    coordinator.module = "module"
    coordinator.pin = "1234"

    class Api:
        async def post_menu(self, module, tree, ido, payload):
            return module, tree, ido, payload

    coordinator.api = Api()
    assert await coordinator._post_menu("MS", "9", {"value": 15}) == (
        "module", "MS", "9", {"value": 15, "pin": "1234"}
    )
