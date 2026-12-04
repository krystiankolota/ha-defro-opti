"""Native weekly schedule controls, with no network calls."""

import asyncio
from copy import deepcopy
from datetime import time, timezone
from types import SimpleNamespace

import pytest
from homeassistant.components import time as ha_time
from homeassistant.config_entries import ConfigEntries
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry, entity_registry

from custom_components.defro_opti.api import EmodulApiError, EmodulAuthError
from custom_components.defro_opti.const import PLATFORMS
from custom_components.defro_opti.coordinator import DefroCoordinator
from custom_components.defro_opti.number import async_setup_entry as setup_numbers
from custom_components.defro_opti.schedule import parse_day
from custom_components.defro_opti.time import async_setup_entry as setup_times


def day(ido=234, day_id=0, label="Monday"):
    bounds = [0, 480, 630, 960, 1290, 1439]
    return {
        "id": ido, "type": 100, "_label": label, "_depth": 3,
        "params": {
            "type": 0, "dayId": day_id, "access": True,
            "cols": [
                {"txtId": 76, "min": 0, "max": 3, "interval": 1},
                {"txtId": 737, "min": 10, "max": 30, "interval": 1},
            ],
            "rows": [
                {"startTime": start, "endTime": end,
                 "valueFirstColumn": index % 4, "valueSecondColumn": 20 + index}
                for index, (start, end) in enumerate(zip(bounds, bounds[1:]))
            ],
        },
    }


async def collect_entities(platform, coordinator):
    entry = SimpleNamespace(domain="defro_opti", entry_id="test")
    hass = SimpleNamespace(data={entry.domain: {entry.entry_id: coordinator}})
    entities = []
    await platform(hass, entry, entities.extend)
    return entities


async def test_schedule_number_controls_exist_and_are_enabled():
    hierarchical_day = day(label="Root / Child / Monday")
    hierarchical_day["_leaf_label"] = "Monday"
    coordinator = SimpleNamespace(
        module="module", last_update_success=True,
        translations={"76": "Gear", "737": "Temp"},
        data={"menus": {"MU": [hierarchical_day, day(875, 1, "Tuesday")]}},
    )
    numbers = await collect_entities(setup_numbers, coordinator)
    assert len(numbers) == 10
    assert len({entity.unique_id for entity in numbers}) == 10
    assert not any(" Temp" in entity.name for entity in numbers)
    assert all(entity.entity_registry_enabled_default and entity.available for entity in numbers)
    gear = next(entity for entity in numbers if entity.name == "Monday Period 1 Gear")
    assert gear.suggested_object_id == "Root / Child / Monday Period 1 Gear"
    assert hierarchical_day["_label"] == "Root / Child / Monday"
    assert hierarchical_day["_depth"] == 3
    assert (gear.native_value, gear.native_min_value, gear.native_max_value, gear.native_step) == (
        0, 0, 3, 1,
    )
    ids_by_name = {entity.name: entity.unique_id for entity in numbers}
    coordinator.data = deepcopy(coordinator.data)
    coordinator.data["menus"]["MU"].reverse()
    assert {
        e.name: e.unique_id for e in await collect_entities(setup_numbers, coordinator)
    } == ids_by_name


async def test_hierarchical_schedule_boundary_preserves_slash_in_suffix(coordinator):
    item = coordinator.data["menus"]["MU"][1]
    item.update(_label="Root / Schedule / Monday", _leaf_label="Monday")
    name = "Monday Period 1 end / Period 2 start"
    boundary = await named(setup_times, coordinator, name)
    assert boundary.suggested_object_id == f"Root / Schedule / {name}"


@pytest.mark.parametrize(
    ("platform", "suffix", "key"),
    [
        (setup_numbers, "Period 1 Gear", "row_0_column_0"),
        (setup_times, "Period 1 end / Period 2 start", "boundary_0"),
    ],
)
async def test_numeric_hierarchical_schedule_day_uses_day_number(coordinator, platform, suffix, key):
    item = coordinator.data["menus"]["MU"][1]
    item.update(_label="Root / Schedule / 407", _leaf_label="407")
    item["params"]["dayId"] = 3
    before = deepcopy(item)
    control = next(
        entity for entity in await collect_entities(platform, coordinator)
        if entity.unique_id == f"module_MU_234_schedule_{key}"
    )
    assert control.name == f"Day 4 {suffix}"
    assert control.suggested_object_id == f"Root / Schedule / 407 {suffix}"
    assert control.entity_registry_enabled_default and control.available
    assert item == before


async def test_schedule_without_access_field_is_accepted_on_setup(coordinator):
    coordinator.data["menus"]["MU"][1]["params"].pop("access")
    numbers = await collect_entities(setup_numbers, coordinator)
    assert len(numbers) == 10
    assert all(entity.available for entity in numbers)


class MenuApi:
    def __init__(self, coordinator, items):
        self.lock = coordinator.write_lock
        self.items = deepcopy(items)
        self.calls = []
        self.posts = []

    async def get_menu(self, module, tree):
        assert self.lock.locked()
        self.calls.append(("get", module, tree))
        return {"data": {"elements": deepcopy(self.items)}}

    async def post_menu(self, module, tree, ido, payload):
        assert self.lock.locked()
        self.calls.append(("post", module, tree, ido))
        self.posts.append(payload)
        target = next(item for item in self.items if item["id"] == ido)
        for old, new in zip(target["params"]["rows"], payload["universal_schedule"], strict=True):
            old.update(startTime=new["start"], endTime=new["end"],
                       valueFirstColumn=new["interval"], valueSecondColumn=new["temp"])


@pytest.fixture
def coordinator():
    instance = object.__new__(DefroCoordinator)
    instance.module = "module"
    instance.last_update_success = True
    instance.translations = {"76": "Gear", 737: "Temp"}
    instance.write_lock = asyncio.Lock()
    items = [day(875, 1, "Tuesday"), day()]
    instance.data = {"menus": {"MU": items, "MI": [day(42)]}}
    instance.api = MenuApi(instance, items)

    async def refresh():
        assert not instance.write_lock.locked()
        instance.api.calls.append(("refresh",))

    instance.async_refresh = refresh
    return instance


async def named(platform, coordinator, name):
    return next(e for e in await collect_entities(platform, coordinator) if e.name == name)


async def test_time_controls_expose_only_internal_boundaries(coordinator):
    assert "time" in PLATFORMS
    controls = await collect_entities(setup_times, coordinator)
    assert len(controls) == 8
    assert len({entity.unique_id for entity in controls}) == 8
    assert all(entity.entity_registry_enabled_default and entity.available for entity in controls)
    assert [entity.native_value for entity in controls if entity.name.startswith("Monday ")] == [
        time(8), time(10, 30), time(16), time(21, 30),
    ]
    coordinator.data["menus"]["MU"] = [day(875, 1, "Tuesday")]
    monday = next(e for e in controls if e.name.startswith("Monday "))
    assert monday.native_value is None
    assert not monday.available
    with pytest.raises(HomeAssistantError, match="unavailable"):
        await monday.async_set_value(time(8, 15))
    assert coordinator.api.calls == []


async def test_neutral_names_and_limits_follow_coordinator_data(coordinator):
    item = coordinator.data["menus"]["MU"][1]
    item["_label"] = "407"
    coordinator.translations.clear()
    control = await named(setup_numbers, coordinator, "Day 1 Period 1 Column 1")
    item["params"]["cols"][0].update(max=4, interval=0.5)
    assert (control.native_value, control.native_max_value, control.native_step) == (0, 4, 0.5)


async def test_boundary_write_reads_fresh_and_posts_only_selected_day(coordinator):
    boundary = await named(setup_times, coordinator, "Monday Period 1 end / Period 2 start")
    other_day = deepcopy(coordinator.api.items[0])
    coordinator.api.items[1]["params"]["rows"][2]["valueSecondColumn"] = 27
    cached = deepcopy(coordinator.data)
    await boundary.async_set_value(time(8, 15))
    assert coordinator.api.calls == [
        ("get", "module", "MU"), ("post", "module", "MU", 234), ("refresh",),
    ]
    assert coordinator.api.posts == [{"universal_schedule": [
        {"start": 0, "end": 495, "interval": 0, "temp": 20},
        {"start": 495, "end": 630, "interval": 1, "temp": 21},
        {"start": 630, "end": 960, "interval": 2, "temp": 27},
        {"start": 960, "end": 1290, "interval": 3, "temp": 23},
        {"start": 1290, "end": 1439, "interval": 0, "temp": 24},
    ]}]
    assert coordinator.api.items[0] == other_day
    assert coordinator.data == cached


async def test_time_service_refreshes_after_in_flight_poll(tmp_path):
    hass = HomeAssistant(str(tmp_path))
    entry = SimpleNamespace(
        data={"module": "module"}, async_on_unload=lambda _: None, pref_disable_polling=False,
    )
    poll_has_old_mu, finish_poll, post_done = (asyncio.Event() for _ in range(3))
    hold_poll = False

    async def empty_response(*args):
        return {}

    async def get_menu(module, tree):
        nonlocal hold_poll
        if tree == "MU":
            return deepcopy(menu_api.items)
        if tree == "MI" and hold_poll:
            hold_poll = False
            poll_has_old_mu.set()
            await finish_poll.wait()
        return []

    async def post_menu(*args):
        await menu_api.post_menu(*args)
        post_done.set()

    api = SimpleNamespace(get_module=empty_response, get_i18n=empty_response,
                          get_alarm_history=empty_response, get_menu=get_menu,
                          post_menu=post_menu)
    coordinator = DefroCoordinator(hass, entry, api)
    menu_api = MenuApi(coordinator, [{**day(), "name": "Monday"}])
    coordinator._debounced_refresh.cooldown = 0

    try:
        await coordinator.async_refresh()
        hass.config_entries = ConfigEntries(hass, {})
        await hass.config_entries.async_initialize()
        device_registry.async_setup(hass)
        await device_registry.async_load(hass, load_empty=True)
        await entity_registry.async_load(hass, load_empty=True)
        assert await ha_time.async_setup(hass, {})
        boundary = await named(setup_times, coordinator, "Monday Period 1 end / Period 2 start")
        # The standalone time platform has no config entry to attach a device to.
        boundary._attr_device_info = None
        await hass.data[ha_time.DATA_COMPONENT].async_add_entities([boundary])
        entity_id = boundary.entity_id
        assert hass.states.get(entity_id).state == "08:00:00"

        coordinator._async_unsub_refresh()
        hold_poll = True
        async with asyncio.timeout(2), asyncio.TaskGroup() as tasks:
            poll = tasks.create_task(coordinator._handle_refresh_interval())
            await poll_has_old_mu.wait()
            tasks.create_task(hass.services.async_call(
                "time", "set_value", {"entity_id": entity_id, "time": "08:15:00"},
                blocking=True,
            ))
            await post_done.wait()
            # Let the zero-cooldown debounce timer run while the old poll is held.
            await asyncio.sleep(0)
            await asyncio.sleep(0)
            assert not coordinator.write_lock.locked()
            assert not poll.done()
            finish_poll.set()

        assert hass.states.get(entity_id).state == "08:15:00"
        assert boundary.native_value == time(8, 15)
    finally:
        await coordinator.async_shutdown()
        await hass.async_stop()


@pytest.mark.parametrize(("column", "value", "wire"), [("Gear", 3.0, "interval")])
async def test_number_write_replaces_only_its_column(coordinator, column, value, wire):
    control = await named(setup_numbers, coordinator, f"Monday Period 2 {column}")
    await control.async_set_native_value(value)
    expected = [
        {"start": 0, "end": 480, "interval": 0, "temp": 20},
        {"start": 480, "end": 630, "interval": 1, "temp": 21},
        {"start": 630, "end": 960, "interval": 2, "temp": 22},
        {"start": 960, "end": 1290, "interval": 3, "temp": 23},
        {"start": 1290, "end": 1439, "interval": 0, "temp": 24},
    ]
    expected[1][wire] = int(value)
    assert coordinator.api.posts == [{"universal_schedule": expected}]
    assert type(coordinator.api.posts[0]["universal_schedule"][1][wire]) is int
    assert coordinator.api.calls == [
        ("get", "module", "MU"), ("post", "module", "MU", 234), ("refresh",),
    ]


@pytest.mark.parametrize("value", [True, "2", None, float("nan"), float("inf"), -1, 4, 1.5])
async def test_rejects_invalid_numeric_input(coordinator, value):
    gear = await named(setup_numbers, coordinator, "Monday Period 2 Gear")
    with pytest.raises(HomeAssistantError, match="limits and match its step"):
        await gear.async_set_native_value(value)
    assert coordinator.api.posts == []


def test_temperature_payload_validation_preserves_other_row_values():
    item = day()
    item["params"]["cols"][1].update(min=20.1, max=25.1, interval=0.1)
    item["params"]["rows"][0]["valueSecondColumn"] = 20.1
    schedule = parse_day(item)
    with pytest.raises(HomeAssistantError, match="match its step"):
        schedule.update_payload(0, 1, 20.300000000000004)
    payload = schedule.update_payload(0, 1, 20.3)["universal_schedule"]
    assert payload[0] == {"start": 0, "end": 480, "interval": 0, "temp": 20.3}
    assert payload[1]["temp"] == 21


@pytest.mark.parametrize("value", [
    time(8, 1), time(8, 15, 1), time(8, 15, microsecond=1), time(8, 15, tzinfo=timezone.utc),
    time(0), time(10, 30), time(10, 45), time(23, 59),
])
async def test_rejects_invalid_or_collapsing_boundary(coordinator, value):
    boundary = await named(setup_times, coordinator, "Monday Period 1 end / Period 2 start")
    with pytest.raises(HomeAssistantError, match="Choose"):
        await boundary.async_set_value(value)
    assert coordinator.api.posts == []


@pytest.mark.parametrize(("column", "value"), [(None, time(10, 15))])
async def test_revalidates_requested_change_on_fresh_data(coordinator, column, value):
    params = coordinator.api.items[1]["params"]
    params["rows"][1]["endTime"] = params["rows"][2]["startTime"] = 615
    params["cols"][1]["max"] = 25
    control = await named(setup_times, coordinator, "Monday Period 1 end / Period 2 start")
    setter = control.async_set_value
    with pytest.raises(HomeAssistantError):
        await setter(value)
    assert coordinator.api.calls == [("get", "module", "MU")]


async def test_revoked_access_in_fresh_or_cached_data(coordinator):
    number = await named(setup_numbers, coordinator, "Monday Period 2 Gear")
    coordinator.api.items[1]["params"]["access"] = False
    with pytest.raises(HomeAssistantError, match="Schedule day is unavailable"):
        await number.async_set_native_value(2)
    assert coordinator.api.calls == [("get", "module", "MU")]

    coordinator.data["menus"]["MU"][1]["params"]["access"] = False
    coordinator.data["menus"]["MU"][1]["access"] = True  # Not the schedule access field.
    assert not number.available
    with pytest.raises(HomeAssistantError, match="Schedule control is unavailable"):
        await number.async_set_native_value(2)
    assert coordinator.api.calls == [("get", "module", "MU")]


@pytest.mark.parametrize(("path", "replacement"), [
    (("id",), True),
    (("type",), "100"),
    (("params", "dayId"), 7),
    (("params", "dayId"), False),
    (("params", "type"), False),
    (("params", "type"), 1),
    (("params", "access"), None),
    (("params", "access"), 1),
    (("params", "cols"), []),
    (("params", "cols", 0), None),
    (("params", "cols", 0, "min"), 4),
    (("params", "cols", 0, "max"), "3"),
    (("params", "cols", 0, "interval"), 0),
    (("params", "cols", 0, "interval"), float("inf")),
    (("params", "rows"), {}),
    (("params", "rows", 0), None),
    (("params", "rows", 0, "startTime"), False),
    (("params", "rows", 0, "startTime"), 15),
    (("params", "rows", 0, "endTime"), 481),
    (("params", "rows", 1, "startTime"), 495),
    (("params", "rows", 4, "endTime"), 1440),
    (("params", "rows", 1, "valueFirstColumn"), True),
    (("params", "rows", 1, "valueSecondColumn"), None),
    (("params", "rows", 1, "valueSecondColumn"), 31),
])
async def test_malformed_day_is_rejected_on_setup_and_on_fresh_write(coordinator, path, replacement):
    boundary = await named(setup_times, coordinator, "Monday Period 1 end / Period 2 start")
    malformed = coordinator.api.items[1]
    target = malformed
    for field in path[:-1]:
        target = target[field]
    target[path[-1]] = replacement
    with pytest.raises(HomeAssistantError, match="Schedule day is unavailable"):
        await boundary.async_set_value(time(8, 15))
    assert coordinator.api.calls == [("get", "module", "MU")]

    coordinator.data["menus"]["MU"][1] = deepcopy(malformed)
    assert not boundary.available
    assert len(await collect_entities(setup_times, coordinator)) == 4
    assert len(await collect_entities(setup_numbers, coordinator)) == 5


@pytest.mark.parametrize("change", ["different day", "fewer periods", "duplicate ID", "missing field"])
async def test_fresh_layout_must_still_identify_safe_target(coordinator, change):
    gear = await named(setup_numbers, coordinator, "Monday Period 2 Gear")
    item = coordinator.api.items[1]
    if change == "different day":
        item["params"]["dayId"] = 2
    elif change == "fewer periods":
        rows = item["params"]["rows"]
        rows[1]["endTime"] = rows.pop(2)["endTime"]
    elif change == "duplicate ID":
        coordinator.api.items[0]["id"] = str(item["id"])
    else:
        del item["params"]["rows"][2]["valueFirstColumn"]
    with pytest.raises(HomeAssistantError, match="Schedule day is unavailable"):
        await gear.async_set_native_value(2)
    assert coordinator.api.calls == [("get", "module", "MU")]


@pytest.mark.parametrize(("method", "error"), [
    ("get_menu", EmodulAuthError("HTTP 403")),
    ("post_menu", EmodulAuthError("HTTP 403")),
    ("get_menu", EmodulApiError("Unable to reach eModul")),
    ("post_menu", EmodulApiError("HTTP 500")),
])
async def test_api_errors_surface_and_release_lock_without_refresh(coordinator, monkeypatch, method, error):
    gear = await named(setup_numbers, coordinator, "Monday Period 2 Gear")
    attempts = []

    async def fail(*args):
        attempts.append(args)
        raise error

    monkeypatch.setattr(coordinator.api, method, fail)
    with pytest.raises(HomeAssistantError) as raised:
        await gear.async_set_native_value(2)
    assert str(raised.value) == str(error)
    assert len(attempts) == 1
    assert not coordinator.write_lock.locked()
    assert ("refresh",) not in coordinator.api.calls


async def test_concurrent_edits_serialize_get_and_post_and_preserve_both(coordinator, monkeypatch):
    boundary = await named(setup_times, coordinator, "Monday Period 1 end / Period 2 start")
    gear = await named(setup_numbers, coordinator, "Monday Period 2 Gear")
    api = coordinator.api
    post_entered, finish_post = asyncio.Event(), asyncio.Event()
    post_menu = api.post_menu

    async def blocked_first_post(*args):
        if not post_entered.is_set():
            post_entered.set()
            await finish_post.wait()
        await post_menu(*args)

    monkeypatch.setattr(api, "post_menu", blocked_first_post)
    async with asyncio.timeout(2):
        async with asyncio.TaskGroup() as tasks:
            tasks.create_task(boundary.async_set_value(time(8, 15)))
            await post_entered.wait()
            tasks.create_task(gear.async_set_native_value(2))
            await asyncio.sleep(0)
            assert api.calls == [("get", "module", "MU")]
            finish_post.set()
    assert api.calls == [
        ("get", "module", "MU"), ("post", "module", "MU", 234), ("refresh",),
        ("get", "module", "MU"), ("post", "module", "MU", 234), ("refresh",),
    ]
    assert api.posts[1]["universal_schedule"][1] == {
        "start": 495, "end": 630, "interval": 2, "temp": 21,
    }


async def test_quick_writes_merge_when_get_stays_stale(coordinator):
    stale = deepcopy(coordinator.api.items)

    async def get_menu(module, tree):
        assert coordinator.write_lock.locked()
        coordinator.api.calls.append(("get", module, tree))
        return {"data": {"elements": deepcopy(stale)}}

    coordinator.api.get_menu = get_menu
    await coordinator.async_write_schedule(234, 0, 5, 1, 0, 2)
    await coordinator.async_write_schedule(234, 0, 5, 2, 0, 3)
    rows = coordinator.api.posts[1]["universal_schedule"]
    assert rows[1]["interval"] == 2
    assert rows[2]["interval"] == 3


async def test_quick_write_preserves_external_change_after_first_post(coordinator):
    api = coordinator.api
    original_get = api.get_menu
    gets = 0

    async def get_menu(module, tree):
        nonlocal gets
        gets += 1
        if gets == 2:
            api.items[1]["params"]["rows"][3]["valueSecondColumn"] = 28
        return await original_get(module, tree)

    api.get_menu = get_menu
    await coordinator.async_write_schedule(234, 0, 5, 1, 0, 2)
    await coordinator.async_write_schedule(234, 0, 5, 2, 0, 3)
    rows = api.posts[1]["universal_schedule"]
    assert rows[1]["interval"] == 2
    assert rows[2]["interval"] == 3
    assert rows[3]["temp"] == 28
