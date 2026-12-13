"""View type `rooms`: one dashboard section per Home Assistant area, built automatically.

The TV never sees `rooms`: the integration sends it as a normal `dashboard` view and
sends it again whenever areas, devices or entities change.
"""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import (
    area_registry as ar,
    device_registry as dr,
    entity_registry as er,
    floor_registry as fr,
)

from .const import VIEW_DASHBOARD

# Order of cards inside a room; domains not listed are not added automatically.
ROOM_DOMAINS = ["climate", "light", "switch", "fan", "cover", "lock", "media_player", "camera", "scene"]
DEFAULT_ROOM_DOMAINS = ROOM_DOMAINS


def expand_rooms(hass: HomeAssistant, view: dict[str, Any]) -> dict[str, Any]:
    """Turn a stored `rooms` view into the `dashboard` view the TV renders."""
    options = view.get("options", {})
    domains = options.get("domains") or DEFAULT_ROOM_DOMAINS
    areas = ar.async_get(hass)
    floors = fr.async_get(hass)
    devices = dr.async_get(hass)

    wanted = options.get("areas") or [
        area.id
        for area in sorted(
            areas.async_list_areas(),
            key=lambda a: (
                _floor_level(floors, a.floor_id),
                a.name.casefold(),
            ),
        )
    ]

    by_area: dict[str, list[tuple[int, str, str]]] = {area_id: [] for area_id in wanted}
    for entry in er.async_get(hass).entities.values():
        if entry.disabled_by or entry.hidden_by or entry.entity_category or entry.domain not in domains:
            continue
        area_id = entry.area_id
        if area_id is None and entry.device_id and (device := devices.async_get(entry.device_id)):
            area_id = device.area_id
        if area_id not in by_area or (state := hass.states.get(entry.entity_id)) is None:
            continue
        name = state.attributes.get("friendly_name") or entry.entity_id
        by_area[area_id].append((domains.index(entry.domain), name.casefold(), entry.entity_id))

    sections = []
    for area_id in wanted:
        if (area := areas.async_get_area(area_id)) and by_area[area_id]:
            sections.append({"title": area.name, "entities": [e for _, _, e in sorted(by_area[area_id])]})

    return {
        **view,
        "type": VIEW_DASHBOARD,
        "entities": [],
        "options": {
            "columns": options.get("columns", 4),
            "chips": options.get("chips", []),
            "sections": sections,
        },
    }


def _floor_level(floors: fr.FloorRegistry, floor_id: str | None) -> float:
    floor = floors.async_get_floor(floor_id) if floor_id else None
    return floor.level if floor and floor.level is not None else float("inf")
