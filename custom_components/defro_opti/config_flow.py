"""Config flow for a direct eModul connection."""

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.helpers import selector
from .api import EmodulApi, EmodulApiError, EmodulAuthError
from .const import CONF_API_TOKEN, CONF_MODULE, CONF_SERVICE_PIN, CONF_USER_ID, DOMAIN
from .coordinator import _items


class DefroOptiFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 2

    def __init__(self):
        self._data = {}
        self._modules = []
        self._reauth_entry = None

    async def async_step_reauth(self, entry_data):
        self._reauth_entry = self.hass.config_entries.async_get_entry(self.context["entry_id"])
        self._data = dict(self._reauth_entry.data)
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input=None):
        errors = {}
        if user_input is not None:
            data = {**self._reauth_entry.data,
                    CONF_API_TOKEN: user_input[CONF_API_TOKEN].strip(),
                    CONF_SERVICE_PIN: user_input.get(CONF_SERVICE_PIN, "").strip()}
            api = EmodulApi(self.hass, data[CONF_USER_ID], data[CONF_API_TOKEN])
            try:
                await api.get_modules()
                await api.get_module(data[CONF_MODULE])
                await api.get_menu(data[CONF_MODULE], "MU")
                await api.get_menu(data[CONF_MODULE], "MI")
            except EmodulAuthError:
                errors["base"] = "invalid_auth"
            except EmodulApiError:
                errors["base"] = "cannot_connect"
            else:
                self.hass.config_entries.async_update_entry(self._reauth_entry, data=data)
                await self.hass.config_entries.async_reload(self._reauth_entry.entry_id)
                return self.async_abort(reason="reauth_successful")
        schema = vol.Schema({
            vol.Required(CONF_API_TOKEN, default=self._data.get(CONF_API_TOKEN, "")):
                selector.TextSelector(selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)),
            vol.Optional(CONF_SERVICE_PIN, default=self._data.get(CONF_SERVICE_PIN, "")): selector.TextSelector(),
        })
        return self.async_show_form(step_id="reauth_confirm", data_schema=schema, errors=errors)

    async def async_step_user(self, user_input=None):
        errors = {}
        if user_input is not None:
            self._data = {
                CONF_USER_ID: str(user_input[CONF_USER_ID]).strip(),
                CONF_API_TOKEN: user_input[CONF_API_TOKEN].strip(),
                CONF_SERVICE_PIN: user_input.get(CONF_SERVICE_PIN, "").strip(),
            }
            api = EmodulApi(self.hass, self._data[CONF_USER_ID], self._data[CONF_API_TOKEN])
            try:
                self._modules = _items(await api.get_modules())
            except EmodulAuthError:
                errors["base"] = "invalid_auth"
            except EmodulApiError:
                errors["base"] = "cannot_connect"
            else:
                if not self._modules:
                    errors["base"] = "no_modules"
                elif len(self._modules) == 1:
                    module = self._modules[0]
                    udid = str(module.get("udid", module.get("id", "")))
                    if not udid:
                        errors["base"] = "no_modules"
                    else:
                        return await self._create(module)
                else:
                    return await self.async_step_module()
        schema = vol.Schema({
            vol.Required(CONF_USER_ID): selector.TextSelector(),
            vol.Required(CONF_API_TOKEN): selector.TextSelector(
                selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
            ),
            vol.Optional(CONF_SERVICE_PIN, default=""): selector.TextSelector(),
        })
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    async def async_step_module(self, user_input=None):
        choices = {
            str(item.get("udid", item.get("id"))): str(item.get("name", item.get("title", item.get("udid", item.get("id")))))
            for item in self._modules
            if item.get("udid", item.get("id")) is not None
        }
        if user_input is not None:
            module = next((m for m in self._modules if str(m.get("udid", m.get("id"))) == user_input[CONF_MODULE]), None)
            if module is not None:
                return await self._create(module)
        return self.async_show_form(
            step_id="module",
            data_schema=vol.Schema({vol.Required(CONF_MODULE): vol.In(choices)}),
        )

    async def _create(self, module):
        udid = str(module.get("udid", module.get("id")))
        await self.async_set_unique_id(udid)
        self._abort_if_unique_id_configured()
        self._data[CONF_MODULE] = udid
        title = str(module.get("name", module.get("title", "Defro Opti")))
        return self.async_create_entry(title=title, data=self._data)
