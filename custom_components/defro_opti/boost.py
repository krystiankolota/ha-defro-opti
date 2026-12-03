"""Errors for the guarded fixed boost command."""

from .entity import is_gear_change, item_id


class SecondWriteError(RuntimeError):
    """The first timed write succeeded, but the second write did not."""


def _access(item):
    params = item.get("params")
    return params.get("access") is True if isinstance(params, dict) and "access" in params else item.get("access") is True


def option_value(select, translations=None):
    params = select.get("params", {})
    options = params.get("options", select.get("options", [])) if isinstance(params, dict) else []
    if not isinstance(options, list):
        return None
    translations = translations or {}
    for option in options:
        if isinstance(option, dict):
            key = option.get("txtId", option.get("name", option.get("label")))
            label = translations.get(str(key), key)
            if label == "Bieg 3" or option.get("name") == "Bieg 3" or option.get("label") == "Bieg 3":
                return option.get("value", option.get("id"))
        elif option == "Bieg 3":
            return option
    return None


async def async_fixed_boost(coordinator, targets, sleep, translations=None):
    number, select, number_tree, select_tree = targets()
    if not number or not select or not _access(number) or not (_access(select) or is_gear_change(select_tree, select)):
        raise ValueError("Fixed boost controls are unavailable")
    params = number.get("params", {})
    try:
        minimum = float(params.get("min", number.get("min", 15)))
        maximum = float(params.get("max", number.get("max", 15)))
        step = float(params.get("jump", params.get("step", 1)))
        if not minimum <= 15 <= maximum or step <= 0 or (15 - minimum) % step:
            raise ValueError("15 does not fit the boost number bounds and step")
    except (TypeError, ValueError, ZeroDivisionError) as err:
        raise ValueError("15 does not fit the boost number bounds and step") from err
    await coordinator._post_menu(number_tree, item_id(number), {"value": 15})
    await sleep(5)
    try:
        await coordinator.async_refresh()
        if not coordinator.last_update_success:
            raise SecondWriteError("The timed gear write completed, but refresh failed")
        number, select, number_tree, select_tree = targets()
        if not number or not select or not _access(number) or not (_access(select) or is_gear_change(select_tree, select)):
            raise SecondWriteError("Boost controls became unavailable after the first write")
        value = option_value(select, translations)
        if value is None:
            raise SecondWriteError("The timed gear write completed, but Bieg 3 is no longer available")
        await coordinator._post_menu(select_tree, item_id(select), {"value": value})
    except SecondWriteError:
        raise
    except Exception as err:
        raise SecondWriteError("The timed gear write completed, but selecting Bieg 3 failed") from err
