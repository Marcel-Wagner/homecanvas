"""WebSocket commands used by the TV app."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect

from .const import (
    CONF_DEVICE_ID,
    CONF_REFRESH_TOKEN_ID,
    DOMAIN,
    SIGNAL_CAMERA,
    SIGNAL_CONFIG,
    SIGNAL_NOTIFY,
    SIGNAL_SHOW_VIEW,
)


@callback
def async_register_websocket(hass: HomeAssistant) -> None:
    """Register the commands."""
    websocket_api.async_register_command(hass, ws_subscribe)


@websocket_api.websocket_command(
    {vol.Required("type"): "homecanvas/subscribe", vol.Required("device_id"): str}
)
@callback
def ws_subscribe(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Send the view configuration and keep the TV updated.

    Events: {"type": "config", "config": {...}} and
            {"type": "show_view", "view_id": "..."} and
            {"type": "notification", "title": "..."|null, "message": "..."}.
    """
    from . import build_config  # avoid circular import

    entry = next(
        (
            e
            for e in hass.config_entries.async_entries(DOMAIN)
            if e.data[CONF_DEVICE_ID] == msg["device_id"]
        ),
        None,
    )
    if entry is None:
        connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, "Unknown device")
        return
    # A TV may only read its own configuration; admins may read any (debugging).
    own = connection.refresh_token_id == entry.data[CONF_REFRESH_TOKEN_ID]
    if not own and not connection.user.is_admin:
        connection.send_error(msg["id"], websocket_api.ERR_UNAUTHORIZED, "Not your device")
        return

    @callback
    def send_config(config: dict) -> None:
        connection.send_message(
            websocket_api.event_message(msg["id"], {"type": "config", "config": config})
        )

    @callback
    def send_show_view(view_id: str) -> None:
        connection.send_message(
            websocket_api.event_message(
                msg["id"], {"type": "show_view", "view_id": view_id}
            )
        )

    @callback
    def send_notification(payload: dict) -> None:
        connection.send_message(
            websocket_api.event_message(msg["id"], {"type": "notification", **payload})
        )

    @callback
    def send_camera(payload: dict) -> None:
        connection.send_message(
            websocket_api.event_message(msg["id"], {"type": "camera", **payload})
        )

    device_id = msg["device_id"]
    unsubs = [
        async_dispatcher_connect(hass, SIGNAL_CONFIG.format(device_id), send_config),
        async_dispatcher_connect(hass, SIGNAL_SHOW_VIEW.format(device_id), send_show_view),
        async_dispatcher_connect(hass, SIGNAL_NOTIFY.format(device_id), send_notification),
        async_dispatcher_connect(hass, SIGNAL_CAMERA.format(device_id), send_camera),
    ]

    @callback
    def unsubscribe() -> None:
        for unsub in unsubs:
            unsub()

    connection.subscriptions[msg["id"]] = unsubscribe
    connection.send_result(msg["id"])
    send_config(build_config(hass, entry))
