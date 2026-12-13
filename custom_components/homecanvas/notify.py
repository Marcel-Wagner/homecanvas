"""Notify entity: show a Home Assistant notification on the TV."""

from __future__ import annotations

from homeassistant.components.notify import NotifyEntity, NotifyEntityFeature
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import CONF_DEVICE_ID, DOMAIN, SIGNAL_NOTIFY


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities([HomeCanvasNotifyEntity(entry)])


class HomeCanvasNotifyEntity(NotifyEntity):
    """Banner on the TV. Only visible while the app is open (tvOS limit)."""

    _attr_has_entity_name = True
    _attr_name = None
    _attr_supported_features = NotifyEntityFeature.TITLE

    def __init__(self, entry: ConfigEntry) -> None:
        self._tv_id = entry.data[CONF_DEVICE_ID]
        self._attr_unique_id = self._tv_id
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, self._tv_id)})

    async def async_send_message(self, message: str, title: str | None = None) -> None:
        async_dispatcher_send(
            self.hass,
            SIGNAL_NOTIFY.format(self._tv_id),
            {"title": title, "message": message},
        )
