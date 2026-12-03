"""Fixed-boost ordering and partial-write safety tests."""
import asyncio
import pytest
from custom_components.defro_opti import boost
from custom_components.defro_opti.button import FixedBoostButton


def controls(access=True):
    return (
        {"ido": "15", "type": 1, "access": access, "params": {"min": 0, "max": 30, "jump": 1}},
        {"ido": "16", "type": 11, "access": access, "params": {
            "options": [{"value": 3, "txtId": "Bieg 3"}]
        }},
        "MU",
        "MI",
    )


class API:
    def __init__(self, fail_second=False):
        self.calls, self.fail_second = [], fail_second

    async def post_menu(self, module, tree, ido, payload):
        self.calls.append((module, tree, ido, payload))
        if self.fail_second and len(self.calls) == 2:
            raise RuntimeError("HTTP 403")


class Coordinator:
    def __init__(self, fail_second=False):
        self.api = API(fail_second)
        self.refreshes = 0
        self.last_update_success = True
        self.write_lock = asyncio.Lock()
        self.data = {}

    async def async_refresh(self):
        self.refreshes += 1

    async def _post_menu(self, tree, ido, payload):
        return await self.api.post_menu(self.module, tree, ido, payload)

    module = "module"


@pytest.mark.asyncio
async def test_fixed_boost_order_and_five_second_gap():
    coordinator, waits = Coordinator(), []
    await boost.async_fixed_boost(coordinator, controls, lambda delay: _record(waits, delay))
    assert coordinator.api.calls == [
        ("module", "MU", "15", {"value": 15}),
        ("module", "MI", "16", {"value": 3}),
    ]
    assert waits == [5]
    assert coordinator.refreshes == 1


async def _record(waits, delay):
    waits.append(delay)


@pytest.mark.asyncio
async def test_access_false_after_first_write_stops_second():
    coordinator, calls = Coordinator(), 0

    def targets():
        nonlocal calls
        calls += 1
        return controls(access=calls == 1)

    with pytest.raises(boost.SecondWriteError):
        await boost.async_fixed_boost(coordinator, targets, lambda delay: _record([], delay))
    assert len(coordinator.api.calls) == 1


@pytest.mark.asyncio
async def test_second_write_http_error_is_reported_as_partial_failure():
    coordinator = Coordinator(fail_second=True)
    waits = []
    with pytest.raises(boost.SecondWriteError, match="timed gear write completed"):
        await boost.async_fixed_boost(coordinator, controls, lambda delay: _record(waits, delay))
    assert waits == [5]
    assert len(coordinator.api.calls) == 2


def test_fixed_boost_accepts_only_access_false_gear_select():
    number = {"id": 2803, "type": 106, "_label": "Zmiana biegu",
              "params": {"access": True, "min": 0, "max": 240, "jump": 15}}
    select = {"id": 2800, "type": 11, "_label": "Zmiana biegu",
              "params": {"txtId": 6466, "access": False,
                         "options": [{"value": 3, "txtId": "Bieg 3"}]}}
    coordinator = type("Coordinator", (), {
        "module": "module", "last_update_success": True, "translations": {},
        "data": {"menus": {"MU": [number, select], "MI": [], "MS": []}},
    })()
    button = object.__new__(FixedBoostButton)
    button.coordinator = coordinator
    assert button.available
    number["params"]["access"] = False
    assert not button.available
