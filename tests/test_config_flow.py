"""Config-flow validation with an in-memory eModul API."""
import pytest
from homeassistant import config_entries
from homeassistant.data_entry_flow import AbortFlow

from custom_components.defro_opti import config_flow as flow_module
from custom_components.defro_opti.api import EmodulAuthError
from custom_components.defro_opti.const import CONF_API_TOKEN, CONF_SERVICE_PIN, CONF_USER_ID


class ModulesApi:
    response = [{"udid": "module-1", "name": "Defro"}]
    error = None
    module_error = None
    menu_error = None
    menu_calls = []

    def __init__(self, hass, user_id, token):
        assert token == "redacted-token"

    async def get_modules(self):
        if self.error:
            raise self.error
        return self.response

    async def get_module(self, module):
        assert module == "module-1"
        if self.module_error:
            raise self.module_error
        if self.error:
            raise self.error
        return {"udid": module}

    async def get_menu(self, module, tree):
        assert module == "module-1"
        assert tree in ("MU", "MI")
        type(self).menu_calls.append(tree)
        if self.menu_error and tree == "MI":
            raise self.menu_error
        return []


def build_flow(monkeypatch, duplicate=False):
    flow = flow_module.DefroOptiFlow()
    flow.hass = object()
    monkeypatch.setattr(flow_module, "EmodulApi", ModulesApi)

    async def set_unique(self, value):
        self.unique = value

    def abort_if_duplicate(self):
        if duplicate:
            raise AbortFlow("already_configured")

    def create_entry(self, title, data):
        return {"title": title, "data": data}

    def show_form(self, **kwargs):
        return kwargs

    monkeypatch.setattr(flow_module.DefroOptiFlow, "async_set_unique_id", set_unique)
    monkeypatch.setattr(flow_module.DefroOptiFlow, "_abort_if_unique_id_configured", abort_if_duplicate)
    monkeypatch.setattr(flow_module.DefroOptiFlow, "async_create_entry", create_entry)
    monkeypatch.setattr(flow_module.DefroOptiFlow, "async_show_form", show_form)
    return flow


@pytest.mark.asyncio
async def test_valid_single_module_entry(monkeypatch):
    ModulesApi.error = None
    flow = build_flow(monkeypatch)
    result = await flow.async_step_user({
        CONF_USER_ID: "user-1", CONF_API_TOKEN: "redacted-token", CONF_SERVICE_PIN: ""
    })
    assert result["title"] == "Defro"
    assert result["data"]["module"] == "module-1"
    assert flow.unique == "module-1"


@pytest.mark.asyncio
async def test_invalid_auth_is_presented_in_flow(monkeypatch):
    ModulesApi.error = EmodulAuthError("HTTP 403")
    flow = build_flow(monkeypatch)
    result = await flow.async_step_user({
        CONF_USER_ID: "user-1", CONF_API_TOKEN: "redacted-token"
    })
    assert result["step_id"] == "user"
    assert result["errors"] == {"base": "invalid_auth"}
    ModulesApi.error = None


@pytest.mark.asyncio
async def test_duplicate_module_aborts(monkeypatch):
    ModulesApi.error = None
    flow = build_flow(monkeypatch, duplicate=True)
    with pytest.raises(AbortFlow):
        await flow.async_step_user({
            CONF_USER_ID: "user-1", CONF_API_TOKEN: "redacted-token"
        })


@pytest.mark.asyncio
async def test_reauth_updates_token_and_pin_in_existing_entry(monkeypatch):
    flow = build_flow(monkeypatch)
    ModulesApi.module_error = None
    entry = type("Entry", (), {
        "data": {CONF_USER_ID: "user-1", CONF_API_TOKEN: "old", CONF_SERVICE_PIN: "",
                 "module": "module-1"},
        "entry_id": "entry-1",
    })()
    flow._reauth_entry = entry
    updated = {}

    class ConfigEntries:
        def async_update_entry(self, target, data):
            updated.update(data)

        async def async_reload(self, entry_id):
            assert entry_id == "entry-1"

    flow.hass = type("Hass", (), {"config_entries": ConfigEntries()})()
    result = await flow.async_step_reauth_confirm({
        CONF_API_TOKEN: "redacted-token", CONF_SERVICE_PIN: "1234"
    })
    assert result["reason"] == "reauth_successful"
    assert updated[CONF_API_TOKEN] == "redacted-token"
    assert updated[CONF_SERVICE_PIN] == "1234"
    assert updated["module"] == "module-1"


@pytest.mark.asyncio
async def test_reauth_does_not_update_when_selected_module_is_unavailable(monkeypatch):
    ModulesApi.module_error = EmodulAuthError("HTTP 403")
    flow = build_flow(monkeypatch)
    entry = type("Entry", (), {
        "data": {CONF_USER_ID: "user-1", CONF_API_TOKEN: "old", CONF_SERVICE_PIN: "",
                 "module": "module-1"},
        "entry_id": "entry-1",
    })()
    flow._reauth_entry = entry

    class ConfigEntries:
        def async_update_entry(self, target, data):
            pytest.fail("Entry updated despite unavailable module")

        async def async_reload(self, entry_id):
            pytest.fail("Entry reloaded despite unavailable module")

    flow.hass = type("Hass", (), {"config_entries": ConfigEntries()})()
    result = await flow.async_step_reauth_confirm({
        CONF_API_TOKEN: "redacted-token", CONF_SERVICE_PIN: "1234"
    })
    assert result["step_id"] == "reauth_confirm"
    assert result["errors"] == {"base": "invalid_auth"}
    ModulesApi.module_error = None


@pytest.mark.asyncio
async def test_reauth_does_not_update_when_menu_is_unavailable(monkeypatch):
    ModulesApi.module_error = None
    ModulesApi.menu_calls = []
    ModulesApi.menu_error = EmodulAuthError("HTTP 403")
    flow = build_flow(monkeypatch)
    entry = type("Entry", (), {
        "data": {CONF_USER_ID: "user-1", CONF_API_TOKEN: "old", CONF_SERVICE_PIN: "",
                 "module": "module-1"},
        "entry_id": "entry-1",
    })()
    flow._reauth_entry = entry

    class ConfigEntries:
        def async_update_entry(self, target, data):
            pytest.fail("Entry updated despite unavailable menu")

        async def async_reload(self, entry_id):
            pytest.fail("Entry reloaded despite unavailable menu")

    flow.hass = type("Hass", (), {"config_entries": ConfigEntries()})()
    result = await flow.async_step_reauth_confirm({
        CONF_API_TOKEN: "redacted-token", CONF_SERVICE_PIN: "1234"
    })
    assert result["step_id"] == "reauth_confirm"
    assert result["errors"] == {"base": "invalid_auth"}
    assert ModulesApi.menu_calls == ["MU", "MI"]
    ModulesApi.menu_error = None
