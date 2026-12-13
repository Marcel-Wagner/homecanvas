"""Config flow (pairing) and options flow (views) for HomeCanvas."""

from __future__ import annotations

from datetime import timedelta
from typing import Any
import uuid

import voluptuous as vol

from homeassistant.auth.const import GROUP_ID_USER
from homeassistant.auth.models import TOKEN_TYPE_LONG_LIVED_ACCESS_TOKEN, User
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import callback
from homeassistant.data_entry_flow import section
from homeassistant.helpers import selector

from .const import (
    CONF_CODE,
    CONF_DEVICE_ID,
    CONF_REFRESH_TOKEN_ID,
    CONF_USER_ID,
    CONF_VIEWS,
    DASHBOARD_SECTIONS,
    DOMAIN,
    TOKEN_LIFETIME_DAYS,
    VIEW_AMBIENT,
    VIEW_DASHBOARD,
    VIEW_ENERGY,
    VIEW_ROOMS,
    VIEW_TILES,
    VIEW_TYPES,
)
from .pairing import get_manager
from .rooms import ROOM_DOMAINS

ENERGY_KEYS = ["solar_power", "grid_power", "battery_power", "battery_soc", "home_power"]


class HomeCanvasConfigFlow(ConfigFlow, domain=DOMAIN):
    """Pair an Apple TV by entering the code it shows."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            code = user_input[CONF_CODE].replace(" ", "")
            pairing = get_manager(self.hass).by_code(code)
            if pairing is None:
                errors["base"] = "invalid_code"
            else:
                existing = await self.async_set_unique_id(pairing.device_id)
                user: User | None = None
                if existing is not None:
                    # Same TV pairs again: replace its token, keep its views.
                    user = await self.hass.auth.async_get_user(existing.data[CONF_USER_ID])
                    if user and (
                        old := user.refresh_tokens.get(existing.data[CONF_REFRESH_TOKEN_ID])
                    ):
                        self.hass.auth.async_remove_refresh_token(old)
                if user is None:
                    # A dedicated non-admin user per TV: visible and revocable
                    # in the HA user list, and it cannot log in interactively.
                    # Not local_only: many TVs reach HA through a domain or
                    # reverse proxy, where HA would reject a local-only user.
                    user = await self.hass.auth.async_create_user(
                        f"HomeCanvas {pairing.device_name}",
                        group_ids=[GROUP_ID_USER],
                    )
                elif user.local_only:
                    await self.hass.auth.async_update_user(user, local_only=False)
                refresh = await self.hass.auth.async_create_refresh_token(
                    user,
                    client_name=f"HomeCanvas {pairing.device_name}",
                    token_type=TOKEN_TYPE_LONG_LIVED_ACCESS_TOKEN,
                    access_token_expiration=timedelta(days=TOKEN_LIFETIME_DAYS),
                )
                pairing.access_token = self.hass.auth.async_create_access_token(refresh)
                data = {
                    CONF_DEVICE_ID: pairing.device_id,
                    CONF_USER_ID: user.id,
                    CONF_REFRESH_TOKEN_ID: refresh.id,
                }
                if existing is not None:
                    return self.async_update_reload_and_abort(
                        existing, data=data, reason="repaired"
                    )
                return self.async_create_entry(title=pairing.device_name, data=data)

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema({vol.Required(CONF_CODE): str}),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return HomeCanvasOptionsFlow()


def _entities(domain: str | list[str] | None = None, multiple: bool = False):
    config = selector.EntitySelectorConfig(multiple=multiple)
    if domain:
        config["domain"] = domain
    return selector.EntitySelector(config)


TITLE = {vol.Required("title"): selector.TextSelector()}

TYPE_SCHEMAS: dict[str, vol.Schema] = {
    VIEW_TILES: vol.Schema(
        {
            **TITLE,
            vol.Required("entities"): _entities(multiple=True),
            vol.Required("columns", default=4): selector.NumberSelector(
                selector.NumberSelectorConfig(min=3, max=6, step=1, mode="slider")
            ),
        }
    ),
    VIEW_AMBIENT: vol.Schema(
        {
            **TITLE,
            vol.Required("show_clock", default=True): selector.BooleanSelector(),
            vol.Optional("weather_entity"): _entities("weather"),
            vol.Optional("entities"): _entities(multiple=True),
        }
    ),
    VIEW_ENERGY: vol.Schema(
        {**TITLE, **{vol.Optional(key): _entities("sensor") for key in ENERGY_KEYS}}
    ),
    VIEW_ROOMS: vol.Schema(
        {
            **TITLE,
            vol.Optional("areas"): selector.AreaSelector(selector.AreaSelectorConfig(multiple=True)),
            vol.Optional("domains", default=ROOM_DOMAINS): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=ROOM_DOMAINS, multiple=True, translation_key="room_domain"
                )
            ),
            vol.Optional("chips"): _entities(multiple=True),
            vol.Required("columns", default=4): selector.NumberSelector(
                selector.NumberSelectorConfig(min=4, max=6, step=1, mode="slider")
            ),
        }
    ),
    VIEW_DASHBOARD: vol.Schema(
        {
            **TITLE,
            vol.Optional("chips"): _entities(multiple=True),
            vol.Required("columns", default=4): selector.NumberSelector(
                selector.NumberSelectorConfig(min=4, max=6, step=1, mode="slider")
            ),
            **{
                vol.Required(f"section_{i}"): section(
                    vol.Schema(
                        {
                            vol.Optional("title"): selector.TextSelector(),
                            vol.Optional("entities"): _entities(multiple=True),
                        }
                    ),
                    {"collapsed": i > 2},
                )
                for i in range(1, DASHBOARD_SECTIONS + 1)
            },
        }
    ),
}


def _dashboard_from_form(values: dict[str, Any]) -> dict[str, Any]:
    """Form slots section_1..n -> ordered list of non-empty sections."""
    sections = []
    for i in range(1, DASHBOARD_SECTIONS + 1):
        slot = values.pop(f"section_{i}", None) or {}
        if slot.get("entities"):
            sections.append({"title": slot.get("title", ""), "entities": slot["entities"]})
    values["sections"] = sections
    values["chips"] = values.get("chips") or []
    return values


def _dashboard_to_form(options: dict[str, Any]) -> dict[str, Any]:
    """Stored sections -> form slots, for editing."""
    form = {k: v for k, v in options.items() if k != "sections"}
    for i, slot in enumerate(options.get("sections", [])[:DASHBOARD_SECTIONS], start=1):
        form[f"section_{i}"] = {k: v for k, v in slot.items() if v}
    return form


class HomeCanvasOptionsFlow(OptionsFlow):
    """Add, edit, remove and reorder the views of one TV."""

    def __init__(self) -> None:
        self._draft: dict[str, Any] = {}

    @property
    def _views(self) -> list[dict[str, Any]]:
        return [dict(v) for v in self.config_entry.options.get(CONF_VIEWS, [])]

    def _view_selector(self) -> selector.SelectSelector:
        return selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=[
                    selector.SelectOptionDict(value=v["id"], label=v["title"])
                    for v in self._views
                ]
            )
        )

    def _save(self, views: list[dict[str, Any]]) -> ConfigFlowResult:
        return self.async_create_entry(data={CONF_VIEWS: views})

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        options = ["add_view"]
        if self._views:
            options += ["edit_view", "move_view", "remove_view"]
        return self.async_show_menu(step_id="init", menu_options=options)

    async def async_step_add_view(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            self._draft = {"id": uuid.uuid4().hex[:8], "type": user_input["type"]}
            return await self.async_step_view()
        return self.async_show_form(
            step_id="add_view",
            data_schema=vol.Schema(
                {
                    vol.Required("type", default=VIEW_TILES): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=VIEW_TYPES, translation_key="view_type"
                        )
                    )
                }
            ),
        )

    async def async_step_edit_view(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            self._draft = next(v for v in self._views if v["id"] == user_input["view"])
            return await self.async_step_view()
        return self.async_show_form(
            step_id="edit_view",
            data_schema=vol.Schema({vol.Required("view"): self._view_selector()}),
        )

    async def async_step_view(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Type specific form, shared by add and edit."""
        view_type = self._draft["type"]
        errors: dict[str, str] = {}
        if user_input is not None:
            values = dict(user_input)
            if view_type == VIEW_DASHBOARD:
                values = _dashboard_from_form(values)
            if view_type == VIEW_ENERGY and not any(user_input.get(k) for k in ENERGY_KEYS):
                errors["base"] = "energy_needs_sensor"
            elif view_type == VIEW_DASHBOARD and not (values["sections"] or values["chips"]):
                errors["base"] = "dashboard_needs_entities"
            else:
                view = {
                    "id": self._draft["id"],
                    "type": view_type,
                    "title": values.pop("title"),
                    "entities": values.pop("entities", []),
                    "options": values,
                }
                if "columns" in view["options"]:
                    view["options"]["columns"] = int(view["options"]["columns"])
                views = self._views
                for index, existing in enumerate(views):
                    if existing["id"] == view["id"]:
                        views[index] = view
                        break
                else:
                    views.append(view)
                return self._save(views)

        options = self._draft.get("options", {})
        if view_type == VIEW_DASHBOARD:
            options = _dashboard_to_form(options)
        current = user_input or {
            "title": self._draft.get("title"),
            "entities": self._draft.get("entities"),
            **options,
        }
        return self.async_show_form(
            step_id="view",
            data_schema=self.add_suggested_values_to_schema(
                TYPE_SCHEMAS[view_type],
                {k: v for k, v in current.items() if v is not None},
            ),
            errors=errors,
            description_placeholders={"type": view_type},
        )

    async def async_step_move_view(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            views = self._views
            index = next(i for i, v in enumerate(views) if v["id"] == user_input["view"])
            view = views.pop(index)
            target = {
                "first": 0,
                "up": max(index - 1, 0),
                "down": min(index + 1, len(views)),
                "last": len(views),
            }[user_input["position"]]
            views.insert(target, view)
            return self._save(views)
        return self.async_show_form(
            step_id="move_view",
            data_schema=vol.Schema(
                {
                    vol.Required("view"): self._view_selector(),
                    vol.Required("position", default="up"): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=["first", "up", "down", "last"],
                            translation_key="position",
                        )
                    ),
                }
            ),
        )

    async def async_step_remove_view(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return self._save([v for v in self._views if v["id"] != user_input["view"]])
        return self.async_show_form(
            step_id="remove_view",
            data_schema=vol.Schema({vol.Required("view"): self._view_selector()}),
        )
