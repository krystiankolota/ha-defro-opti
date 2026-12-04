"""Periodic eModul data collection and menu translation helpers."""

from __future__ import annotations

import asyncio
import time
from copy import deepcopy
from dataclasses import replace
from datetime import timedelta
from typing import Any

from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import EmodulApi
from .const import CONF_MODULE, CONF_SERVICE_PIN, DOMAIN, POLL_INTERVAL


def _items(payload: Any) -> list[dict]:
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if isinstance(payload, dict):
        data = payload.get("data")
        if isinstance(data, dict) and isinstance(data.get("elements"), list):
            return [item for item in data["elements"] if isinstance(item, dict)]
        for key in ("items", "data", "modules", "menu", "tiles", "rows"):
            value = payload.get(key)
            if isinstance(value, list):
                return [item for item in value if isinstance(item, dict)]
        return [payload]
    return []


def menu_depth(item: dict, by_id: dict[str, dict]) -> int:
    depth, parent, seen = 0, item.get("parentId"), set()
    while parent is not None and str(parent) not in seen:
        seen.add(str(parent))
        node = by_id.get(str(parent))
        if node is None:
            break
        depth += 1
        parent = node.get("parentId")
    return depth


def _leaf_label(item: dict, translations: dict) -> str:
    key = item.get("txtId", item.get("name", item.get("label", item.get("ido", "Item"))))
    label = translations.get(str(key), translations.get(key, key)) if isinstance(translations, dict) else key
    return str(label)


def _label(item: dict, by_id: dict[str, dict], translations: dict) -> str:
    names = [_leaf_label(item, translations)]
    parent, seen = item.get("parentId"), set()
    while parent is not None and str(parent) not in seen:
        seen.add(str(parent))
        node = by_id.get(str(parent))
        if node is None:
            break
        parent_key = node.get("txtId", node.get("name", node.get("label")))
        if parent_key is not None:
            names.insert(0, str(translations.get(str(parent_key), parent_key)))
        parent = node.get("parentId")
    return " / ".join(names)


def _schedule_layout(schedule):
    return (
        schedule.day_id,
        len(schedule.rows),
        tuple((column.minimum, column.maximum, column.step, column.text_id)
              for column in schedule.columns),
    )


class DefroCoordinator(DataUpdateCoordinator):
    def __init__(self, hass, entry, api: EmodulApi | None = None):
        super().__init__(hass, logger=__import__("logging").getLogger(__name__),
                         name=DOMAIN, update_interval=timedelta(seconds=POLL_INTERVAL),
                         config_entry=entry)
        self.entry = entry
        self.api = api or EmodulApi(hass, entry.data["user_id"], entry.data["api_token"])
        self.module = entry.data[CONF_MODULE]
        self.pin = entry.data.get(CONF_SERVICE_PIN)
        self.write_lock = asyncio.Lock()
        self._schedule_writes = {}
        self.translations: dict = {}
        self._translations_loaded = False

    async def _async_update_data(self):
        from .api import EmodulApiError, EmodulAuthError

        try:
            if not self._translations_loaded:
                locale = getattr(self.hass.config, "language", None) or "en"
                try:
                    raw_i18n = await self.api.get_i18n(locale)
                except (EmodulApiError, EmodulAuthError):
                    raw_i18n = {}
                translated = raw_i18n.get("translations", raw_i18n.get("data", raw_i18n)) if isinstance(raw_i18n, dict) else {}
                self.translations = translated if isinstance(translated, dict) else {}
                if not self.translations and locale != "pl":
                    try:
                        raw_i18n = await self.api.get_i18n("pl")
                    except (EmodulApiError, EmodulAuthError):
                        raw_i18n = {}
                    translated = raw_i18n.get("translations", raw_i18n.get("data", raw_i18n)) if isinstance(raw_i18n, dict) else {}
                    self.translations = translated if isinstance(translated, dict) else {}
                self._translations_loaded = True
            module = await self.api.get_module(self.module)
            tile_payload = module.get("tiles", module) if isinstance(module, dict) else module
            if isinstance(tile_payload, dict) and isinstance(tile_payload.get("elements"), list):
                tile_payload = tile_payload["elements"]
            tiles = _items(tile_payload)
            menus = {}
            for tree in ("MU", "MI"):
                menus[tree] = _items(await self.api.get_menu(self.module, tree))
            ms_error = alarms_error = None
            menus["MS"] = []
            if self.pin:
                try:
                    menus["MS"] = _items(await self.api.get_menu(self.module, "MS", self.pin))
                except (EmodulAuthError, EmodulApiError) as err:
                    ms_error = str(err)
                    __import__("logging").getLogger(__name__).warning("MS menu unavailable (%s)", type(err).__name__)
            try:
                alarms = await self.api.get_alarm_history(self.module)
            except (EmodulAuthError, EmodulApiError) as err:
                alarms_error = str(err)
                alarms = None
                __import__("logging").getLogger(__name__).warning("Alarm history unavailable (%s)", type(err).__name__)
            normalized = {}
            for tree, entries in menus.items():
                by_id = {str(entry.get("id", entry.get("ido"))): entry for entry in entries}
                normalized[tree] = [
                    {**item, "_depth": menu_depth(item, by_id),
                     "_label": _label(item, by_id, self.translations),
                     "_leaf_label": _leaf_label(item, self.translations)}
                    for item in entries
                ]
            return {"module": module, "tiles": tiles, "menus": normalized, "alarms": alarms,
                    "ms_error": ms_error, "alarms_error": alarms_error}
        except EmodulAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except EmodulApiError as err:
            raise UpdateFailed(str(err)) from err

    async def async_write(self, tree: str, ido: str, payload: dict, *, allow_gear_change=False):
        from homeassistant.exceptions import HomeAssistantError
        from .api import EmodulApiError, EmodulAuthError
        from .entity import is_gear_change, item_access, item_id

        async with self.write_lock:
            if not self.last_update_success:
                raise HomeAssistantError("Coordinator data is unavailable")
            item = next(
                (item for item in ((self.data or {}).get("menus", {}).get(tree, []))
                 if str(item_id(item)) == str(ido)),
                None,
            )
            gear_change = allow_gear_change and is_gear_change(tree, item)
            if item is None or (item_access(item) is not True and not gear_change):
                raise HomeAssistantError("Control is unavailable")
            try:
                return await self._post_menu(tree, ido, payload)
            except (EmodulApiError, EmodulAuthError) as err:
                raise HomeAssistantError(str(err)) from err

    async def async_set_gear(self, select_tree, select_id, gear_value, sleep=asyncio.sleep):
        """Set a valid override duration before changing the fan gear."""
        from math import isfinite
        from homeassistant.exceptions import HomeAssistantError
        from .api import EmodulApiError, EmodulAuthError
        from .entity import is_gear_change, is_gear_duration, item_id, item_params, item_value

        def valid(value, params):
            try:
                number = float(value)
                low = float(params.get("min"))
                high = float(params.get("max"))
                step = float(params.get("jump", params.get("step")))
                return (isfinite(number) and isfinite(low) and isfinite(high) and isfinite(step)
                        and number > 0 and low <= number <= high and step > 0
                        and abs((number - low) / step - round((number - low) / step)) < 1e-9)
            except (TypeError, ValueError, ZeroDivisionError):
                return False

        async with self.write_lock:
            if not self.last_update_success:
                raise HomeAssistantError("Coordinator data is unavailable")
            menus = (self.data or {}).get("menus", {})
            select = next((item for item in menus.get(select_tree, [])
                           if str(item_id(item)) == str(select_id)), None)
            if select is None or not is_gear_change(select_tree, select):
                raise HomeAssistantError("Gear control is unavailable")
            duration = next((item for item in menus.get("MI", [])
                             if is_gear_duration("MI", item)), None)
            if duration is None:
                raise HomeAssistantError("Override duration control is unavailable")
            params = item_params(duration)
            value = item_value(duration)
            remembered = getattr(self, "_gear_duration_write", None)
            if (isinstance(remembered, dict)
                    and time.monotonic() - remembered.get("time", 0) <= 120
                    and valid(remembered.get("value"), params)):
                value = remembered["value"]
            if not valid(value, params):
                value = params.get("default", duration.get("default"))
            if not valid(value, params):
                raise HomeAssistantError("Override duration has no valid positive value")
            try:
                await self._post_menu("MI", item_id(duration), {"value": value})
            except (EmodulApiError, EmodulAuthError) as err:
                raise HomeAssistantError(str(err)) from err
            await sleep(5)
            try:
                return await self._post_menu(select_tree, item_id(select), {"value": gear_value})
            except (EmodulApiError, EmodulAuthError) as err:
                raise HomeAssistantError(
                    f"Gear write failed; duration write already took effect: {err}"
                ) from err

    async def _post_menu(self, tree: str, ido: str, payload: dict):
        write_payload = dict(payload)
        if tree == "MS" and self.pin:
            write_payload.setdefault("pin", self.pin)
        result = await self.api.post_menu(self.module, tree, ido, write_payload)
        if tree == "MI" and "value" in payload:
            from .entity import is_gear_duration, item_id

            duration = next(
                (item for item in (self.data or {}).get("menus", {}).get("MI", [])
                 if str(item_id(item)) == str(ido) and is_gear_duration("MI", item)),
                None,
            )
            if duration is not None:
                self._gear_duration_write = {
                    "value": payload["value"],
                    "time": time.monotonic(),
                }
                params = duration.get("params")
                if isinstance(params, dict):
                    params["value"] = payload["value"]
                else:
                    duration["params"] = {"value": payload["value"]}
        return result

    async def async_write_schedule(self, ido, day_id, row_count, index, column, value):
        """Validate and update a single schedule day against a fresh MU read."""
        from homeassistant.exceptions import HomeAssistantError

        from .api import EmodulApiError, EmodulAuthError
        from .schedule import find_day, parse_day

        async with self.write_lock:
            if not self.last_update_success:
                raise HomeAssistantError("Coordinator data is unavailable")
            try:
                items = _items(await self.api.get_menu(self.module, "MU"))
                schedule = parse_day(find_day(items, ido))
                if schedule is None or schedule.day_id != day_id or len(schedule.rows) != row_count:
                    raise HomeAssistantError("Schedule day is unavailable or its layout has changed")
                memory = getattr(self, "_schedule_writes", None)
                if memory is None:
                    self._schedule_writes = memory = {}
                remembered = memory.get(str(ido))
                now = time.monotonic()
                stale_rows = deepcopy(schedule.rows)
                if remembered is not None:
                    if now - remembered["time"] > 120:
                        self._schedule_writes.pop(str(ido), None)
                    elif _schedule_layout(schedule) == remembered["layout"]:
                        if schedule.rows == remembered["posted_rows"]:
                            self._schedule_writes.pop(str(ido), None)
                        elif schedule.rows == remembered["stale_rows"]:
                            schedule = replace(schedule, rows=deepcopy(remembered["posted_rows"]))
                            stale_rows = deepcopy(remembered["stale_rows"])
                        else:
                            self._schedule_writes.pop(str(ido), None)
                    else:
                        self._schedule_writes.pop(str(ido), None)
                payload = schedule.update_payload(index, column, value)
                # This helper does not acquire write_lock again.
                await self._post_menu("MU", ido, payload)
                self._schedule_writes[str(ido)] = {
                    "time": time.monotonic(),
                    "layout": _schedule_layout(schedule),
                    "stale_rows": stale_rows,
                    "posted_rows": deepcopy(payload["universal_schedule"]),
                }
            except (EmodulApiError, EmodulAuthError) as err:
                raise HomeAssistantError(str(err)) from err
        # Wait behind any in-flight poll; a debounced request can be dropped.
        await self.async_refresh()
