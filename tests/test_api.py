"""Network client contract tests; responses are entirely local fakes."""
from contextlib import asynccontextmanager
from unittest.mock import patch

import pytest

from custom_components.defro_opti.api import EmodulApi, EmodulApiError, EmodulAuthError


class Response:
    def __init__(self, status=200, data=None):
        self.status, self.data = status, data

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def json(self, **kwargs):
        return self.data


class Session:
    def __init__(self, status=200, data=None):
        self.status, self.data, self.calls = status, data, []

    def request(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        return Response(self.status, self.data)


@pytest.mark.asyncio
async def test_https_bearer_and_redirects_disabled():
    session = Session(data=[{"udid": "u"}])
    with patch("custom_components.defro_opti.api.async_get_clientsession", return_value=session):
        assert await EmodulApi(object(), "user", "never-log-token").get_modules() == [{"udid": "u"}]
    args, kwargs = session.calls[0]
    assert args == ("GET", "https://emodul.eu/api/v1/users/user/modules")
    assert kwargs["headers"]["Authorization"] == "Bearer never-log-token"
    assert kwargs["allow_redirects"] is False


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [401, 403])
async def test_auth_responses_are_distinct(status):
    with patch("custom_components.defro_opti.api.async_get_clientsession", return_value=Session(status)):
        with pytest.raises(EmodulAuthError):
            await EmodulApi(object(), "u", "secret").get_modules()


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [400, 500])
async def test_other_http_errors(status):
    with patch("custom_components.defro_opti.api.async_get_clientsession", return_value=Session(status)):
        with pytest.raises(EmodulApiError):
            await EmodulApi(object(), "u", "secret").get_modules()


@pytest.mark.asyncio
async def test_menu_write_payload_path_and_security():
    session = Session(data={"ok": True})
    with patch("custom_components.defro_opti.api.async_get_clientsession", return_value=session):
        await EmodulApi(object(), "u", "secret").post_menu("module", "MU", "15", {"value": 20})
    args, kwargs = session.calls[0]
    assert args == ("POST", "https://emodul.eu/api/v1/users/u/modules/module/menu/MU/ido/15")
    assert kwargs["json"] == {"value": 20}
    assert kwargs["allow_redirects"] is False


@pytest.mark.asyncio
async def test_module_scoped_menu_and_alarm_urls():
    session = Session(data=[])
    with patch("custom_components.defro_opti.api.async_get_clientsession", return_value=session):
        api = EmodulApi(object(), "u", "secret")
        await api.get_menu("m", "MU", "0:1234")
        await api.get_alarm_history("m")
    assert session.calls[0][0] == (
        "GET", "https://emodul.eu/api/v1/users/u/modules/m/menu/MU/0:1234"
    )
    assert session.calls[1][0][1].startswith(
        "https://emodul.eu/api/v1/users/u/modules/m/alarm_history/from/"
    )
