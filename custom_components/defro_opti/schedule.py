"""Validation and shared entity behavior for eModul type-100 schedules."""

from dataclasses import dataclass
from fractions import Fraction
from math import isfinite

from homeassistant.exceptions import HomeAssistantError

from .entity import DefroEntity

END_OF_DAY = 23 * 60 + 59
VALUE_FIELDS = ("interval", "temp")
ROW_FIELDS = {
    "start": "startTime",
    "end": "endTime",
    "interval": "valueFirstColumn",
    "temp": "valueSecondColumn",
}


def _number(value):
    return type(value) is int or (type(value) is float and isfinite(value))


@dataclass(frozen=True)
class Column:
    minimum: int | float
    maximum: int | float
    step: int | float
    text_id: int | str | None

    def accepts(self, value):
        if not _number(value) or not self.minimum <= value <= self.maximum:
            return False
        # Compare the API's decimal numbers exactly, without rounding to a step.
        offset = Fraction(str(value)) - Fraction(str(self.minimum))
        return offset % Fraction(str(self.step)) == 0


def _internal_boundary(value):
    return type(value) is int and 0 < value < END_OF_DAY and value % 15 == 0


def _schedule_id(item):
    if isinstance(item, dict):
        value = item.get("id")
        if type(value) is int or (type(value) is str and value.strip()):
            return value
    return None


def find_day(items, ido):
    # IDs that stringify alike address the same API endpoint. Reject ambiguity
    # and require the same ID representation as the original entity.
    address = str(ido)
    match = None
    for item in items:
        candidate = _schedule_id(item)
        if candidate is not None and str(candidate) == address:
            if candidate != ido or match is not None:
                return None
            match = item
    return match


@dataclass(frozen=True)
class DaySchedule:
    day_id: int
    columns: tuple[Column, Column]
    rows: list[dict]

    def update_payload(self, index, column, value):
        rows = [row.copy() for row in self.rows]
        if column is None:
            if not (
                0 <= index < len(rows) - 1
                and _internal_boundary(value)
                and rows[index]["start"] < value < rows[index + 1]["end"]
            ):
                raise HomeAssistantError(
                    "Choose a quarter-hour boundary strictly between its neighboring times"
                )
            rows[index]["end"] = rows[index + 1]["start"] = value
        else:
            if not (
                0 <= index < len(rows) and column in (0, 1)
                and self.columns[column].accepts(value)
            ):
                raise HomeAssistantError(
                    "Schedule value must be within the column limits and match its step"
                )
            # Match the vendor's JSON representation for whole numbers.
            rows[index][VALUE_FIELDS[column]] = (
                int(value) if type(value) is float and value.is_integer() else value
            )
        return {"universal_schedule": rows}


def parse_day(item):
    """Return only accessible, contiguous full days in the verified wire format."""
    if _schedule_id(item) is None or type(item.get("type")) is not int or item["type"] != 100:
        return None
    params = item.get("params")
    if not isinstance(params, dict):
        return None
    if "access" in params and params["access"] is not True:
        return None
    kind, day_id = params.get("type"), params.get("dayId")
    if type(kind) is not int or kind != 0 or type(day_id) is not int or not 0 <= day_id <= 6:
        return None
    rows, cols = params.get("rows"), params.get("cols")
    if not isinstance(rows, list) or not rows or not isinstance(cols, list) or len(cols) != 2:
        return None

    columns = []
    for col in cols:
        if not isinstance(col, dict):
            return None
        low, high, step = col.get("min"), col.get("max"), col.get("interval")
        if not all(_number(v) for v in (low, high, step)) or low > high or step <= 0:
            return None
        columns.append(Column(low, high, step, col.get("txtId")))

    payload_rows = []
    previous_end = 0
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            return None
        wire = {key: row.get(field) for key, field in ROW_FIELDS.items()}
        start, end = wire["start"], wire["end"]
        if type(start) is not int or start != previous_end or type(end) is not int or end <= start:
            return None
        if index == len(rows) - 1:
            if end != END_OF_DAY:
                return None
        elif not _internal_boundary(end):
            return None
        if not all(col.accepts(wire[key]) for col, key in zip(columns, VALUE_FIELDS)):
            return None
        payload_rows.append(wire)
        previous_end = end
    return DaySchedule(day_id, (columns[0], columns[1]), payload_rows)


def _mu_items(coordinator):
    return (coordinator.data or {}).get("menus", {}).get("MU", [])


def schedule_days(coordinator):
    items = _mu_items(coordinator)
    for item in items:
        schedule = parse_day(item)
        if schedule is not None and find_day(items, _schedule_id(item)) is item:
            yield item, schedule


def _label(text, fallback):
    return text if isinstance(text, str) and text.strip() and not text.strip().isdecimal() else fallback


def column_label(coordinator, column, index):
    text_id = column.text_id
    text = None
    if type(text_id) in (str, int):
        text = coordinator.translations.get(str(text_id), coordinator.translations.get(text_id))
    return _label(text, f"Column {index + 1}")


class ScheduleEntity(DefroEntity):
    def __init__(self, coordinator, item, schedule, index, key, name):
        ido = _schedule_id(item)
        fallback = f"Day {schedule.day_id + 1}"
        day = _label(item.get("_label"), fallback)
        super().__init__(coordinator, f"MU_{ido}_schedule_{key}", f"{day} {name}", item)
        # Keep the original name for object IDs; replace only the display name.
        leaf = item.get("_leaf_label")
        if isinstance(leaf, str) and leaf.strip().isdecimal():
            self._attr_name = f"{fallback} {name}"
        self._item_id = ido
        self._day_id = schedule.day_id
        self._row_count = len(schedule.rows)
        self._index = index
        self._attr_entity_registry_enabled_default = True

    @property
    def current_item(self):
        return find_day(_mu_items(self.coordinator), self._item_id)

    @property
    def schedule(self):
        schedule = parse_day(self.current_item)
        if schedule and schedule.day_id == self._day_id and len(schedule.rows) == self._row_count:
            return schedule
        return None

    @property
    def available(self):
        return self.coordinator.last_update_success and self.schedule is not None

    async def _async_change(self, column, value):
        if not self.available:
            raise HomeAssistantError("Schedule control is unavailable")
        await self.coordinator.async_write_schedule(
            self._item_id, self._day_id, self._row_count, self._index, column, value
        )
