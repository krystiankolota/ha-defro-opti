"""Read-only eModul sensors."""

from homeassistant.components.sensor import SensorEntity
from homeassistant.const import UnitOfTemperature, UnitOfTime

from .entity import DefroEntity, item_id, item_params, item_type, item_value

WIDGET_UNITS = {
    14: ("d", 1), 15: (None, 1), 16: (UnitOfTime.SECONDS, 1),
    17: (UnitOfTime.MINUTES, 1),
}


async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = hass.data[entry.domain][entry.entry_id]
    entities = []
    for index, item in enumerate(coordinator.data.get("tiles", [])):
        if item.get("visibility", item_params(item).get("visibility", True)) is False:
            continue
        typ, params = item_type(item), item_params(item)
        if typ == 1:
            entities.append(TileSensor(coordinator, item, index, "°C", 10, label_key=params.get("txtId")))
        elif typ == 6:
            for widget_name in ("widget1", "widget2"):
                widget = params.get(widget_name)
                if not isinstance(widget, dict):
                    continue
                if str(widget.get("txtId")) == "6466":
                    continue
                unit = widget.get("unit", -1)
                if str(unit) == "-1":
                    continue
                unit_label, divisor = WIDGET_UNITS.get(int(unit) if str(unit).isdigit() else -1, (None, 1))
                entities.append(TileSensor(coordinator, item, index, unit_label, divisor,
                                           widget_name, widget.get("txtId")))

    for index, item in enumerate(coordinator.data["menus"].get("MI", [])):
        if item_type(item) == 46:
            entities.append(FilterSensor(coordinator, item, index))
    for index, item in enumerate(coordinator.data["menus"].get("MU", [])):
        if item_type(item) == 100:
            entities.append(ScheduleSensor(coordinator, item, index))
    entities.append(GearOverrideRemainingSensor(coordinator))
    entities.append(AlarmSensor(coordinator))
    async_add_entities(entities)


class TileSensor(DefroEntity, SensorEntity):
    def __init__(self, coordinator, item, index, unit, divisor, widget_name=None, label_key=None):
        name = coordinator.translations.get(str(label_key), str(label_key)) if label_key else item.get("_label", item.get("name", item.get("txtId", f"Tile {index + 1}")))
        tile_id = item_id(item)
        key = f"tile_{tile_id if tile_id is not None else index}" + (
            f"_{widget_name}" if widget_name else ""
        )
        super().__init__(coordinator, key, name, item)
        self._tile_index = index
        self._tile_id = tile_id
        self.widget_name = widget_name
        self.unit = unit
        self.divisor = divisor
        if unit == "°C":
            self._attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS

    @property
    def native_value(self):
        try:
            item = self.current_item
            if item is None or item.get("visibility", item_params(item).get("visibility", True)) is False:
                return None
            widget_name = getattr(self, "widget_name", None)
            widget = item_params(item).get(widget_name) if widget_name else None
            value = widget.get("value") if isinstance(widget, dict) else item_value(item)
            value = float(value) / self.divisor
            if value != value or abs(value) == float("inf"):
                return None
            is_gear = isinstance(widget, dict) and str(widget.get("unit")) == "15"
            if is_gear:
                return int(value) if value.is_integer() and 0 <= value <= 3 else None
            return value
        except (TypeError, ValueError, ZeroDivisionError):
            return None

    @property
    def native_unit_of_measurement(self):
        unit = getattr(self, "unit", None)
        return self._attr_native_unit_of_measurement if unit == "°C" else unit


class GearOverrideRemainingSensor(DefroEntity, SensorEntity):
    """Stable remaining-time sensor independent of the swapping tile ID."""

    def __init__(self, coordinator):
        super().__init__(coordinator, "gear_override_remaining", "Gear override remaining")
        self._attr_native_unit_of_measurement = UnitOfTime.MINUTES

    @property
    def native_value(self):
        for tile in (self.coordinator.data or {}).get("tiles", []):
            if item_type(tile) != 6:
                continue
            for name in ("widget1", "widget2"):
                widget = item_params(tile).get(name)
                if (isinstance(widget, dict) and str(widget.get("txtId")) == "6466"
                        and str(widget.get("unit")) == "17"):
                    try:
                        value = float(widget.get("value"))
                        return value if value == value and abs(value) != float("inf") else 0
                    except (TypeError, ValueError):
                        return 0
        return 0


def _table(item, translations):
    params = item_params(item)
    cols = params.get("colsDef", [])
    rows = params.get("rowsData", [])
    if not isinstance(cols, list):
        cols = []
    if not isinstance(rows, list):
        rows = []
    headers = [
        str(translations.get(str(col.get("txtId")), col.get("txtId"))
            if col.get("txtId") is not None else col.get("name", col.get("label", index)))
        if isinstance(col, dict) else str(col)
        for index, col in enumerate(cols)
    ]
    records = []
    for row in rows:
        if isinstance(row, dict):
            records.append(dict(row))
        elif isinstance(row, (list, tuple)):
            records.append({headers[i] if i < len(headers) else str(i): value
                            for i, value in enumerate(row)})
    return headers, records


def _filter_cell_value(cell):
    if not isinstance(cell, dict):
        return cell
    value = cell.get("value")
    if type(value) is int:
        return value
    if isinstance(value, str) and value.removeprefix("-").isdecimal():
        try:
            return int(value)
        except ValueError:
            pass
    return None


class FilterSensor(DefroEntity, SensorEntity):
    def __init__(self, coordinator, item, index):
        super().__init__(coordinator, f"MI_{item_id(item) if item_id(item) is not None else f'filter_{index}'}",
                         item.get("_label", "Filtry - Liczba dni"), item)
        self._tree, self._item_id = "MI", item_id(item)
        self._attr_native_unit_of_measurement = UnitOfTime.DAYS

    @property
    def native_value(self):
        headers, rows = _table(self.item, self.coordinator.translations)
        if rows:
            for row in rows:
                for key, value in row.items():
                    if "dni" in str(key).lower() or "day" in str(key).lower():
                        try:
                            return int(_filter_cell_value(value))
                        except (TypeError, ValueError):
                            pass
            for value in rows[0].values():
                value = _filter_cell_value(value)
                if isinstance(value, int) and not isinstance(value, bool):
                    return value
                if isinstance(value, str) and value.lstrip("-").isdigit():
                    return int(value)
        value = item_value(self.item)
        try:
            return int(value)
        except (TypeError, ValueError):
            return None

    @property
    def extra_state_attributes(self):
        headers, rows = _table(self.item, self.coordinator.translations)
        return {"headers": headers, "rows": rows}


class ScheduleSensor(DefroEntity, SensorEntity):
    def __init__(self, coordinator, item, index):
        super().__init__(coordinator, f"MU_{item_id(item) if item_id(item) is not None else f'schedule_{index}'}",
                         item.get("_label", "Programy"), item)
        self._tree, self._item_id = "MU", item_id(item)

    @property
    def native_value(self):
        params = item_params(self.item)
        rows = params.get("rows", [])
        if not isinstance(rows, list):
            rows = []
        count = params.get("intervalCount", params.get("count", len(rows)))
        try:
            return int(count)
        except (TypeError, ValueError):
            return len(rows)

    @property
    def extra_state_attributes(self):
        params = item_params(self.item)
        rows = params.get("rows", [])
        headers = params.get("cols", [])
        if not isinstance(rows, list): rows = []
        if not isinstance(headers, list): headers = []
        return {"headers": headers, "rows": rows, "interval_count": self.native_value}


class AlarmSensor(DefroEntity, SensorEntity):
    def __init__(self, coordinator):
        super().__init__(coordinator, "alarm_history_30d", "Alarm history (30 days)")

    @property
    def available(self):
        return super().available and not (self.coordinator.data or {}).get("alarms_error")

    @property
    def native_value(self):
        data = self.coordinator.data or {}
        if data.get("alarms_error"):
            return None
        alarms = data.get("alarms")
        if isinstance(alarms, list):
            return len(alarms)
        if isinstance(alarms, dict):
            for key in ("items", "alarms", "data", "history"):
                if isinstance(alarms.get(key), list):
                    return len(alarms[key])
        return 0

    @property
    def extra_state_attributes(self):
        alarms = (self.coordinator.data or {}).get("alarms")
        return {"alarms": alarms}
