"""Companion sensors: the finish time that belongs to an appliance's status sensor.

Washing machines, dishwashers and dryers report their state in one sensor and when
they will be done in another sensor of the same device: a timestamp ("finish time")
or a duration ("remaining time"). The TV only subscribes to the entities of its
views, so the integration names the matching sensor for each status sensor.
"""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

# Words in entity IDs and names of finish or remaining time sensors (EN, DE).
FINISH_WORDS = ("finish", "remaining", "completion", "end_time", "fertig", "rest", "verbleib", "ende")
FINISH_CLASSES = ("timestamp", "duration")


def view_entity_ids(views: list[dict[str, Any]]) -> list[str]:
    """All entity IDs a list of (expanded) views shows."""
    ids: list[str] = []
    for view in views:
        options = view.get("options", {})
        ids += view.get("entities", [])
        ids += options.get("chips", [])
        for section in options.get("sections", []):
            ids += section.get("entities", [])
    return list(dict.fromkeys(ids))


def find_companions(hass: HomeAssistant, views: list[dict[str, Any]]) -> list[dict[str, str]]:
    """`[{"entity_id": status sensor, "finish": finish sensor}]` for the sensors in the views."""
    registry = er.async_get(hass)
    companions = []
    for entity_id in view_entity_ids(views):
        if not entity_id.startswith("sensor."):
            continue
        entry = registry.async_get(entity_id)
        state = hass.states.get(entity_id)
        if entry is None or entry.device_id is None or state is None:
            continue
        # Only status sensors: text states, no numbers, no times themselves.
        if state.attributes.get("device_class") in FINISH_CLASSES or state.attributes.get("state_class"):
            continue
        if finish := _finish_sensor(hass, registry, entry):
            companions.append({"entity_id": entity_id, "finish": finish})
    return companions


def _finish_sensor(hass: HomeAssistant, registry: er.EntityRegistry, status: er.RegistryEntry) -> str | None:
    candidates = []
    for entry in er.async_entries_for_device(registry, status.device_id):
        if entry.domain != "sensor" or entry.entity_id == status.entity_id or entry.disabled_by:
            continue
        state = hass.states.get(entry.entity_id)
        device_class = (state.attributes.get("device_class") if state else None) or entry.device_class or entry.original_device_class
        if device_class not in FINISH_CLASSES:
            continue
        words = " ".join(
            filter(None, [entry.entity_id, entry.original_name, entry.name, entry.translation_key])
        ).casefold()
        if any(word in words for word in FINISH_WORDS):
            # A finish time beats a remaining duration; otherwise keep the registry order.
            candidates.append((device_class != "timestamp", entry.entity_id))
    return min(candidates)[1] if candidates else None
