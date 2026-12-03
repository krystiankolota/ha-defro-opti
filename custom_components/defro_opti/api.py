"""HTTPS client for the documented eModul API."""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

from aiohttp import ClientError
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import API_BASE


class EmodulAuthError(Exception):
    """Authentication or authorization was rejected by eModul."""


class EmodulApiError(Exception):
    """The eModul API returned an unsuccessful response."""


class EmodulApi:
    def __init__(self, hass, user_id: str, token: str) -> None:
        self._hass = hass
        self._user_id = quote(str(user_id), safe="")
        self._token = token

    async def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        session = async_get_clientsession(self._hass)
        url = f"{API_BASE}{path}"
        try:
            async with session.request(
                method,
                url,
                headers={"Authorization": f"Bearer {self._token}", "Accept": "application/json"},
                allow_redirects=False,
                **kwargs,
            ) as response:
                if response.status in (401, 403):
                    raise EmodulAuthError(f"eModul rejected the request (HTTP {response.status})")
                if response.status >= 400 or 300 <= response.status < 400:
                    raise EmodulApiError(f"eModul request failed (HTTP {response.status})")
                if response.status == 204:
                    return None
                try:
                    return await response.json(content_type=None)
                except (ValueError, ClientError) as err:
                    raise EmodulApiError("eModul returned an invalid response") from err
        except (EmodulAuthError, EmodulApiError):
            raise
        except (ClientError, TimeoutError) as err:
            raise EmodulApiError("Unable to reach eModul") from err

    async def get_modules(self):
        return await self._request("GET", f"/users/{self._user_id}/modules")

    async def get_module(self, udid: str):
        return await self._request("GET", f"/users/{self._user_id}/modules/{quote(str(udid), safe='')}")

    async def get_menu(self, udid: str, tree: str, pin: str | None = None):
        path = f"/users/{self._user_id}/modules/{quote(str(udid), safe='')}/menu/{quote(tree, safe='')}"
        if pin is not None:
            pin_path = str(pin) if ":" in str(pin) else f"0:{pin}"
            path += f"/{quote(pin_path, safe=':')}"
        return await self._request("GET", path)

    async def get_alarm_history(self, udid: str, days: int = 30):
        from datetime import date, timedelta

        today = date.today()
        start = today - timedelta(days=days)
        return await self._request(
            "GET",
            f"/users/{self._user_id}/modules/{quote(str(udid), safe='')}/alarm_history/from/{start.isoformat()}/to/{today.isoformat()}/type/all",
        )

    async def get_i18n(self, language: str):
        return await self._request("GET", f"/i18n/{quote(language, safe='')}")

    async def post_menu(self, udid: str, tree: str, ido: str, payload: dict[str, Any]):
        return await self._request(
            "POST",
            f"/users/{self._user_id}/modules/{quote(str(udid), safe='')}/menu/{quote(tree, safe='')}/ido/{quote(str(ido), safe='')}",
            json=payload,
        )
