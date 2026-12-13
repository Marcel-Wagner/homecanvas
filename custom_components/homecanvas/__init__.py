"""HomeCanvas: show Home Assistant entities on Apple TV."""

from __future__ import annotations

import logging

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import Event, HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv, device_registry as dr
from homeassistant.helpers import area_registry as ar, entity_registry as er
from homeassistant.helpers.debounce import Debouncer
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.typing import ConfigType

from .const import (
    CONF_DEVICE_ID,
    CONF_REFRESH_TOKEN_ID,
    CONF_USER_ID,
    CONF_VIEWS,
    DOMAIN,
    PROTOCOL_VERSION,
    SIGNAL_CAMERA,
    SIGNAL_CONFIG,
    SIGNAL_SHOW_VIEW,
    VIEW_ROOMS,
)
from .companions import find_companions
from .pairing import get_manager
from .rooms import expand_rooms
from .websocket_api import async_register_websocket

_LOGGER = logging.getLogger(__name__)
PLATFORMS = [Platform.NOTIFY]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

SERVICE_SHOW_VIEW = "show_view"
SHOW_VIEW_SCHEMA = vol.Schema(
    {
        vol.Required("device_id"): vol.All(cv.ensure_list, [cv.string]),
        vol.Required("view"): cv.string,
    }
)


SERVICE_SHOW_CAMERA = "show_camera"
SHOW_CAMERA_SCHEMA = vol.Schema(
    {
        vol.Required("device_id"): vol.All(cv.ensure_list, [cv.string]),
        vol.Required("entity_id"): cv.entity_domain("camera"),
        vol.Optional("title"): cv.string,
        vol.Optional("message"): cv.string,
        vol.Optional("duration", default=30): vol.All(vol.Coerce(int), vol.Range(min=5, max=300)),
    }
)


def build_config(hass: HomeAssistant, entry: ConfigEntry) -> dict:
    """Build the payload the TV app renders."""
    views = [
        expand_rooms(hass, view) if view["type"] == VIEW_ROOMS else view
        for view in entry.options.get(CONF_VIEWS, [])
    ]
    return {
        "version": PROTOCOL_VERSION,
        "device": {"id": entry.data[CONF_DEVICE_ID], "name": entry.title},
        "views": views,
        "companions": find_companions(hass, views),
    }


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up pairing endpoints, websocket commands and actions."""
    get_manager(hass)
    async_register_websocket(hass)

    def target_entries(call: ServiceCall) -> list[ConfigEntry]:
        """Config entries of the HA devices the action targets."""
        registry = dr.async_get(hass)
        entries = []
        for ha_device_id in call.data["device_id"]:
            device = registry.async_get(ha_device_id)
            tv_id = next(
                (i[1] for i in device.identifiers if i[0] == DOMAIN), None
            ) if device else None
            entry = next(
                (
                    e
                    for e in hass.config_entries.async_entries(DOMAIN)
                    if e.data[CONF_DEVICE_ID] == tv_id
                ),
                None,
            )
            if entry is None:
                raise ServiceValidationError(f"{ha_device_id} is not a HomeCanvas device")
            entries.append(entry)
        return entries

    async def show_view(call: ServiceCall) -> None:
        for entry in target_entries(call):
            tv_id = entry.data[CONF_DEVICE_ID]
            wanted = call.data["view"].casefold()
            view = next(
                (
                    v
                    for v in entry.options.get(CONF_VIEWS, [])
                    if v["id"] == call.data["view"] or v["title"].casefold() == wanted
                ),
                None,
            )
            if view is None:
                raise ServiceValidationError(f"Unknown view: {call.data['view']}")
            async_dispatcher_send(hass, SIGNAL_SHOW_VIEW.format(tv_id), view["id"])

    async def show_camera(call: ServiceCall) -> None:
        payload = {
            "entity_id": call.data["entity_id"],
            "title": call.data.get("title"),
            "message": call.data.get("message"),
            "duration": call.data["duration"],
        }
        for entry in target_entries(call):
            async_dispatcher_send(hass, SIGNAL_CAMERA.format(entry.data[CONF_DEVICE_ID]), payload)

    hass.services.async_register(DOMAIN, SERVICE_SHOW_VIEW, show_view, SHOW_VIEW_SCHEMA)
    hass.services.async_register(DOMAIN, SERVICE_SHOW_CAMERA, show_camera, SHOW_CAMERA_SCHEMA)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up one paired Apple TV."""
    # TVs paired by earlier versions got a local-only user, which HA rejects
    # behind a domain or reverse proxy.
    user = await hass.auth.async_get_user(entry.data[CONF_USER_ID])
    if user is not None and user.local_only:
        await hass.auth.async_update_user(user, local_only=False)
    dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, entry.data[CONF_DEVICE_ID])},
        name=entry.title,
        manufacturer="Apple",
        model="Apple TV (HomeCanvas)",
    )
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))

    # Rooms and companion sensors follow areas, devices and entities: send the
    # configuration again when it changed (once, after a burst of registry changes).
    last_sent: dict[str, dict] = {"config": build_config(hass, entry)}

    async def push_rooms() -> None:
        config = build_config(hass, entry)
        if config != last_sent.get("config"):
            last_sent["config"] = config
            await _async_options_updated(hass, entry)

    debouncer = Debouncer(hass, _LOGGER, cooldown=2, immediate=False, function=push_rooms)
    entry.async_on_unload(debouncer.async_shutdown)

    @callback
    def registry_updated(_event: Event) -> None:
        debouncer.async_schedule_call()

    for event in (
        ar.EVENT_AREA_REGISTRY_UPDATED,
        dr.EVENT_DEVICE_REGISTRY_UPDATED,
        er.EVENT_ENTITY_REGISTRY_UPDATED,
    ):
        entry.async_on_unload(hass.bus.async_listen(event, registry_updated))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def _async_options_updated(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Push the new view configuration to the TV."""
    async_dispatcher_send(
        hass, SIGNAL_CONFIG.format(entry.data[CONF_DEVICE_ID]), build_config(hass, entry)
    )


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a TV."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Revoke the TV's access when it is removed."""
    user = await hass.auth.async_get_user(entry.data[CONF_USER_ID])
    if user is None:
        return
    if token := user.refresh_tokens.get(entry.data[CONF_REFRESH_TOKEN_ID]):
        hass.auth.async_remove_refresh_token(token)
    await hass.auth.async_remove_user(user)
