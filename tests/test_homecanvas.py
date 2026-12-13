"""End-to-end test: pair a TV, configure views, subscribe as the TV."""

import pytest
import voluptuous as vol

from homeassistant.config_entries import SOURCE_USER
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.setup import async_setup_component

from custom_components.homecanvas.const import DOMAIN
TV = {"device_id": "tv-12345678", "device_name": "Wohnzimmer"}


async def _setup(hass):
    # notify depends on repairs, which registers HTTP views. A real instance sets
    # it up during bootstrap; here it must happen before the test client freezes
    # the HTTP router, or the notify platform of the entry fails to load.
    assert await async_setup_component(hass, "notify", {})
    assert await async_setup_component(hass, DOMAIN, {})


async def _pair(hass, client):
    resp = await client.post("/api/homecanvas/pair/start", json=TV)
    assert resp.status == 200
    start = await resp.json()
    poll = {"device_id": TV["device_id"], "secret": start["secret"]}

    resp = await client.post("/api/homecanvas/pair/poll", json=poll)
    assert (await resp.json()) == {"status": "pending"}

    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    bad = await hass.config_entries.flow.async_configure(result["flow_id"], {"code": "abcdef"})
    assert bad["errors"] == {"base": "invalid_code"}
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"code": start["code"]})
    await hass.async_block_till_done()

    resp = await client.post("/api/homecanvas/pair/poll", json=poll)
    ready = await resp.json()
    assert ready["status"] == "ready"
    # token is handed out once
    resp = await client.post("/api/homecanvas/pair/poll", json=poll)
    assert resp.status == 404
    return result, ready["access_token"]


async def test_full_flow(hass: HomeAssistant, hass_client_no_auth, hass_ws_client) -> None:
    await _setup(hass)
    client = await hass_client_no_auth()

    # wrong secret is rejected
    resp = await client.post(
        "/api/homecanvas/pair/poll", json={"device_id": TV["device_id"], "secret": "x" * 20}
    )
    assert resp.status == 404

    result, token = await _pair(hass, client)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    entry = result["result"]
    assert entry.title == "Wohnzimmer"
    assert "access_token" not in entry.data and token not in str(entry.data)

    user = await hass.auth.async_get_user(entry.data["user_id"])
    assert not user.is_admin and not user.local_only

    # add a tile view through the options flow
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    assert flow["type"] is FlowResultType.MENU and flow["menu_options"] == ["add_view"]
    flow = await hass.config_entries.options.async_configure(flow["flow_id"], {"next_step_id": "add_view"})
    flow = await hass.config_entries.options.async_configure(flow["flow_id"], {"type": "tiles"})
    assert flow["step_id"] == "view"
    flow = await hass.config_entries.options.async_configure(
        flow["flow_id"], {"title": "Licht", "entities": ["light.a", "light.b"], "columns": 4}
    )
    assert flow["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()

    # the TV connects with its token and subscribes
    ws = await hass_ws_client(hass, token)
    await ws.send_json({"id": 1, "type": "homecanvas/subscribe", "device_id": TV["device_id"]})
    assert (await ws.receive_json())["success"]
    event = (await ws.receive_json())["event"]
    assert event["type"] == "config"
    views = event["config"]["views"]
    assert views[0]["title"] == "Licht" and views[0]["options"] == {"columns": 4}
    assert views[0]["entities"] == ["light.a", "light.b"]

    # the TV can read states with the normal HA API
    hass.states.async_set("light.a", "on")
    await ws.send_json({"id": 2, "type": "get_states"})
    assert (await ws.receive_json())["success"]

    # add an energy view -> pushed live; validation needs one sensor
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    assert flow["menu_options"] == ["add_view", "edit_view", "move_view", "remove_view"]
    flow = await hass.config_entries.options.async_configure(flow["flow_id"], {"next_step_id": "add_view"})
    flow = await hass.config_entries.options.async_configure(flow["flow_id"], {"type": "energy"})
    flow = await hass.config_entries.options.async_configure(flow["flow_id"], {"title": "Energie"})
    assert flow["errors"] == {"base": "energy_needs_sensor"}
    flow = await hass.config_entries.options.async_configure(
        flow["flow_id"], {"title": "Energie", "solar_power": "sensor.pv"}
    )
    assert flow["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    event = (await ws.receive_json())["event"]
    assert [v["title"] for v in event["config"]["views"]] == ["Licht", "Energie"]
    energy_id = event["config"]["views"][1]["id"]

    # move the energy view to the front
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    flow = await hass.config_entries.options.async_configure(flow["flow_id"], {"next_step_id": "move_view"})
    flow = await hass.config_entries.options.async_configure(flow["flow_id"], {"view": energy_id, "position": "first"})
    await hass.async_block_till_done()
    event = (await ws.receive_json())["event"]
    assert [v["title"] for v in event["config"]["views"]] == ["Energie", "Licht"]

    # action: switch view by title
    device = dr.async_get(hass).async_get_device(identifiers={(DOMAIN, TV["device_id"])})
    await hass.services.async_call(
        DOMAIN, "show_view", {"device_id": device.id, "view": "energie"}, blocking=True
    )
    assert (await ws.receive_json())["event"] == {"type": "show_view", "view_id": energy_id}

    # notification from HA appears on the TV
    notify_id = er.async_get(hass).async_get_entity_id("notify", DOMAIN, TV["device_id"])
    assert notify_id == "notify.wohnzimmer"
    await hass.services.async_call(
        "notify", "send_message",
        {"entity_id": notify_id, "title": "Klingel", "message": "Jemand ist an der Tür"},
        blocking=True,
    )
    assert (await ws.receive_json())["event"] == {
        "type": "notification", "title": "Klingel", "message": "Jemand ist an der Tür"
    }

    # action: camera popup, e.g. for the doorbell
    await hass.services.async_call(
        DOMAIN, "show_camera",
        {"device_id": device.id, "entity_id": "camera.haustuer", "title": "Klingel"},
        blocking=True,
    )
    assert (await ws.receive_json())["event"] == {
        "type": "camera", "entity_id": "camera.haustuer", "title": "Klingel", "message": None, "duration": 30
    }
    with pytest.raises(vol.Invalid):
        await hass.services.async_call(
            DOMAIN, "show_camera", {"device_id": device.id, "entity_id": "light.sofa"}, blocking=True
        )

    # pairing the same TV again keeps the views and replaces the token
    old_refresh = entry.data["refresh_token_id"]
    result, token2 = await _pair(hass, client)
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "repaired"
    assert token2 != token and entry.data["refresh_token_id"] != old_refresh
    assert len(entry.options["views"]) == 2
    assert hass.auth.async_validate_access_token(token) is None
    assert hass.auth.async_validate_access_token(token2) is not None

    # removing the entry removes user and token
    user_id = entry.data["user_id"]
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert await hass.auth.async_get_user(user_id) is None
    assert hass.auth.async_validate_access_token(token2) is None


async def test_foreign_token_rejected(hass: HomeAssistant, hass_client_no_auth, hass_ws_client, hass_read_only_access_token) -> None:
    await _setup(hass)
    client = await hass_client_no_auth()
    await _pair(hass, client)
    ws = await hass_ws_client(hass, hass_read_only_access_token)
    await ws.send_json({"id": 1, "type": "homecanvas/subscribe", "device_id": TV["device_id"]})
    msg = await ws.receive_json()
    assert not msg["success"] and msg["error"]["code"] == "unauthorized"


async def test_local_only_user_migrated(hass: HomeAssistant) -> None:
    """TVs paired by an earlier version must also work through a domain."""
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    user = await hass.auth.async_create_user("HomeCanvas Alt", local_only=True)
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=TV["device_id"],
        data={"device_id": TV["device_id"], "user_id": user.id, "refresh_token_id": "x"},
    )
    entry.add_to_hass(hass)
    await _setup(hass)
    await hass.async_block_till_done()
    assert not (await hass.auth.async_get_user(user.id)).local_only


async def test_dashboard_view(hass: HomeAssistant) -> None:
    """Dashboard form slots become an ordered list of sections, and back."""
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    from custom_components.homecanvas import build_config

    user = await hass.auth.async_create_user("HomeCanvas TV")
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=TV["device_id"],
        data={"device_id": TV["device_id"], "user_id": user.id, "refresh_token_id": "x"},
    )
    entry.add_to_hass(hass)
    await _setup(hass)
    await hass.async_block_till_done()

    async def open_form(menu: str, choice: dict) -> dict:
        flow = await hass.config_entries.options.async_init(entry.entry_id)
        flow = await hass.config_entries.options.async_configure(flow["flow_id"], {"next_step_id": menu})
        return await hass.config_entries.options.async_configure(flow["flow_id"], choice)

    empty = {f"section_{i}": {} for i in range(1, 7)}
    flow = await open_form("add_view", {"type": "dashboard"})
    assert flow["step_id"] == "view"
    flow = await hass.config_entries.options.async_configure(
        flow["flow_id"], {"title": "Leer", "columns": 4, **empty}
    )
    assert flow["errors"] == {"base": "dashboard_needs_entities"}

    form = {
        **empty,
        "title": "Wohnzimmer",
        "columns": 5,
        "chips": ["person.anna"],
        "section_1": {"title": "Klima", "entities": ["climate.wz", "weather.home"]},
        "section_3": {"entities": ["light.sofa"]},  # gaps and untitled sections are fine
    }
    flow = await hass.config_entries.options.async_configure(flow["flow_id"], form)
    assert flow["type"] is FlowResultType.CREATE_ENTRY
    view = build_config(hass, entry)["views"][0]
    assert view["type"] == "dashboard" and view["entities"] == []
    assert view["options"] == {
        "chips": ["person.anna"],
        "columns": 5,
        "sections": [
            {"title": "Klima", "entities": ["climate.wz", "weather.home"]},
            {"title": "", "entities": ["light.sofa"]},
        ],
    }

    # editing shows the stored sections in the form slots again
    flow = await open_form("edit_view", {"view": view["id"]})
    def suggested(schema) -> dict:
        values = {}
        for key, val in schema.schema.items():
            if hasattr(val, "schema") and isinstance(val.schema, vol.Schema):  # section
                values[str(key)] = suggested(val.schema)
            elif key.description and "suggested_value" in key.description:
                values[str(key)] = key.description["suggested_value"]
        return values

    suggested = suggested(flow["data_schema"])
    assert suggested["title"] == "Wohnzimmer"
    assert suggested["section_1"] == {"title": "Klima", "entities": ["climate.wz", "weather.home"]}
    assert suggested["section_2"] == {"entities": ["light.sofa"]}
    assert suggested["section_3"] == {}


async def test_pair_again_keeps_views(hass: HomeAssistant, hass_client_no_auth) -> None:
    """The same TV pairing again replaces its token but keeps entry and views."""
    await _setup(hass)
    client = await hass_client_no_auth()
    result, first_token = await _pair(hass, client)
    entry = result["result"]
    hass.config_entries.async_update_entry(entry, options={"views": [{"id": "v1", "type": "tiles", "title": "T", "entities": [], "options": {}}]})
    old_refresh = entry.data["refresh_token_id"]

    result, second_token = await _pair(hass, client)
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "repaired"
    entries = hass.config_entries.async_entries(DOMAIN)
    assert [e.entry_id for e in entries] == [entry.entry_id]
    assert entries[0].options["views"][0]["id"] == "v1"
    assert entries[0].data["refresh_token_id"] != old_refresh
    assert hass.auth.async_validate_access_token(first_token) is None
    assert hass.auth.async_validate_access_token(second_token) is not None


async def test_rooms_view_follows_areas(hass: HomeAssistant, hass_client_no_auth, hass_ws_client) -> None:
    from datetime import timedelta

    from homeassistant.helpers import area_registry as ar, floor_registry as fr
    from homeassistant.util import dt as dt_util
    from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

    await _setup(hass)
    entities = er.async_get(hass)
    devices = dr.async_get(hass)
    floors = fr.async_get(hass)
    upstairs = floors.async_create("OG", level=1)
    ground = floors.async_create("EG", level=0)
    office = ar.async_get(hass).async_create("Büro", floor_id=upstairs.floor_id)
    living = ar.async_get(hass).async_create("Wohnzimmer", floor_id=ground.floor_id)

    def add(domain, object_id, area=None, device=None, **extra):
        entry = entities.async_get_or_create(domain, "test", object_id, suggested_object_id=object_id, device_id=device, **extra)
        if area:
            entities.async_update_entity(entry.entity_id, area_id=area)
        hass.states.async_set(entry.entity_id, "on", {"friendly_name": object_id})
        return entry.entity_id

    sofa = add("light", "sofa", living.id)
    heating = add("climate", "heizung", living.id)
    add("sensor", "battery", living.id)  # not a room domain
    add("switch", "config_switch", living.id, entity_category=er.EntityCategory.CONFIG)
    # entity without own area inherits the area of its device
    other = MockConfigEntry(domain="test")
    other.add_to_hass(hass)
    lamp_device = devices.async_get_or_create(config_entry_id=other.entry_id, identifiers={("test", "lamp")})
    devices.async_update_device(lamp_device.id, area_id=office.id)
    desk = add("light", "desk", device=lamp_device.id)

    client = await hass_client_no_auth()
    result, token = await _pair(hass, client)
    entry = result["result"]
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    flow = await hass.config_entries.options.async_configure(flow["flow_id"], {"next_step_id": "add_view"})
    flow = await hass.config_entries.options.async_configure(flow["flow_id"], {"type": "rooms"})
    flow = await hass.config_entries.options.async_configure(flow["flow_id"], {"title": "Räume", "columns": 4})
    assert flow["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options["views"][0]["type"] == "rooms"
    await hass.async_block_till_done()

    ws = await hass_ws_client(hass, token)
    await ws.send_json({"id": 1, "type": "homecanvas/subscribe", "device_id": TV["device_id"]})
    assert (await ws.receive_json())["success"]
    view = (await ws.receive_json())["event"]["config"]["views"][0]
    # the TV sees a normal dashboard: ground floor first, thermostat before lights
    assert view["type"] == "dashboard"
    assert view["options"]["sections"] == [
        {"title": "Wohnzimmer", "entities": [heating, sofa]},
        {"title": "Büro", "entities": [desk]},
    ]

    # moving an entity to another area updates the TV
    entities.async_update_entity(sofa, area_id=office.id)
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=5))
    await hass.async_block_till_done()
    view = (await ws.receive_json())["event"]["config"]["views"][0]
    assert view["options"]["sections"] == [
        {"title": "Wohnzimmer", "entities": [heating]},
        {"title": "Büro", "entities": [desk, sofa]},
    ]


async def test_finish_time_companion(hass: HomeAssistant) -> None:
    """A status sensor in a view gets the finish time sensor of its device."""
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    from custom_components.homecanvas import build_config

    await _setup(hass)
    entities = er.async_get(hass)
    other = MockConfigEntry(domain="test")
    other.add_to_hass(hass)

    def device(name):
        return dr.async_get(hass).async_get_or_create(config_entry_id=other.entry_id, identifiers={("test", name)}).id

    def add(object_id, state, device_id, **attributes):
        entry = entities.async_get_or_create("sensor", "test", object_id, suggested_object_id=object_id, device_id=device_id)
        hass.states.async_set(entry.entity_id, state, attributes)
        return entry.entity_id

    washer, dishwasher, lamp = device("washer"), device("dishwasher"), device("lamp")
    washer_state = add("waschmaschine_maschinenzustand", "run", washer)
    add("waschmaschine_links_power", "512", washer, device_class="power", state_class="measurement")
    washer_finish = add("waschmaschine_fertigstellungszeit", "2026-12-11T14:30:00+00:00", washer, device_class="timestamp")
    add("waschmaschine_letzte_wasche", "2026-12-10T09:00:00+00:00", washer, device_class="timestamp")  # not a finish time
    dish_state = add("dishwasher_betriebszustand", "run", dishwasher)
    dish_remaining = add("dishwasher_verbleibende_programmlaufzeit", "1.5", dishwasher, device_class="duration", unit_of_measurement="h")
    lamp_state = add("lamp_status", "ok", lamp)

    user = await hass.auth.async_create_user("HomeCanvas TV")
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=TV["device_id"],
        data={"device_id": TV["device_id"], "user_id": user.id, "refresh_token_id": "x"},
        options={"views": [
            {"id": "a", "type": "tiles", "title": "Geräte", "entities": [washer_state, lamp_state], "options": {}},
            {"id": "b", "type": "dashboard", "title": "Küche", "entities": [],
             "options": {"sections": [{"title": "Haushalt", "entities": [dish_state, washer_finish]}]}},
        ]},
    )
    entry.add_to_hass(hass)

    assert build_config(hass, entry)["companions"] == [
        {"entity_id": washer_state, "finish": washer_finish},
        {"entity_id": dish_state, "finish": dish_remaining},
    ]
