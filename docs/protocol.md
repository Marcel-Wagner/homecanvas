# HomeCanvas protocol (version 1)

Between the Home Assistant integration `homecanvas` and the tvOS app.

## 1. Pairing (no login)

| Step | Call | Response |
|---|---|---|
| TV starts | `POST /api/homecanvas/pair/start` `{device_id, device_name}` | `{code, secret, expires_in}` |
| User enters `code` in the HA dialog "Add HomeCanvas" | – | The integration creates a dedicated non-admin user and a long-lived token per TV |
| TV polls every 3 s | `POST /api/homecanvas/pair/poll` `{device_id, secret}` | `{status: "pending"}` or, once, `{status: "ready", access_token}` |

- Code: 6 digits, valid for 10 minutes, at most 5 pairings at the same time.
- The token is delivered exactly once and is not stored in HA.
- A 404 response to `start` means the integration is not installed → the app offers to enter a token instead.
- Removing the TV in HA deletes its user and token.
- The user is not "local only": the TV may also reach HA through a domain or a reverse proxy. Older pairings are converted on load.
- `start` can be reached without login, also through a public domain. A token is only handed out in exchange for the TV's `secret` and after an admin has entered the code in HA.

## 2. Running (regular HA WebSocket API, `/api/websocket`)

`{"type": "homecanvas/subscribe", "device_id": "..."}` delivers events:

```json
{"type": "config", "config": {
  "version": 1,
  "device": {"id": "tv-…", "name": "Living room"},
  "views": [
    {"id": "a1b2c3d4", "type": "tiles", "title": "Lights",
     "entities": ["light.sofa"], "options": {"columns": 4}},
    {"id": "…", "type": "ambient", "title": "Ambient",
     "entities": ["sensor.outdoor"], "options": {"show_clock": true, "weather_entity": "weather.home"}},
    {"id": "…", "type": "energy", "title": "Energy", "entities": [],
     "options": {"solar_power": "sensor.pv", "grid_power": "…", "battery_power": "…",
                 "battery_soc": "…", "home_power": "…"}},
    {"id": "…", "type": "dashboard", "title": "Living room", "entities": [],
     "options": {"columns": 4,
                 "chips": ["person.anna", "binary_sensor.front_door"],
                 "sections": [
                   {"title": "Climate", "entities": ["climate.living_room", "weather.home", "sensor.outdoor"]},
                   {"title": "Lights", "entities": ["light.sofa", "scene.movie"]}]}}
  ],
  "companions": [
    {"entity_id": "sensor.washing_machine_status", "finish": "sensor.washing_machine_finish_time"}
  ]}}
{"type": "show_view", "view_id": "a1b2c3d4"}
{"type": "notification", "title": "Doorbell", "message": "Someone is at the door"}
{"type": "camera", "entity_id": "camera.front_door", "title": "Doorbell", "message": null, "duration": 30}
```

- `camera` comes from the action `homecanvas.show_camera` (`device_id`, `entity_id`, optional `title`, `message`, `duration` 5–300 s, default 30). The app shows the camera in the bottom right corner without taking focus and closes it after `duration`. It fetches still images through `/api/camera_proxy/<entity_id>` with the token in the header, and the live picture through `camera/stream`, as in full screen.
- `config` arrives right away and after every change in the options dialog.
- `companions` (since integration 0.3.0, missing in older versions): for a status sensor in the views (text state, not a number), the sensor of the same device that holds the finish time, e.g. of a washing machine, dishwasher or dryer. The integration looks for a sensor with `device_class` `timestamp` (finish time, preferred) or `duration` (remaining time) and a word such as "finish", "remaining", "completion", "end_time", "fertig", "rest", "verbleib" or "ende" in its ID or name. The app subscribes to it as well and shows "running until 14:30". When devices or entities change, `config` is sent again if that changes anything.
- The app gets states through HA's `subscribe_entities`, only for the entities of the views and their `companions`.
- Switching through `call_service`.
- Rejected token (`auth_invalid` or HTTP 401): the app stops right away and goes back to pairing. It sends requests with the token (images) only while the WebSocket is authenticated. HA counts every rejected token as a failed login and would otherwise ban the TV's address (`ip_ban_enabled`).
- Camera full screen through HA's `camera/stream` (`format: hls`); the URL contains HA's own short-lived stream token, not the access token.
- Versions: `ha_version` from `auth_ok`; the app reads the integration version with HA's `manifest/get` (`integration: homecanvas`, works without admin rights).
- Calendars: HA's `calendar.get_events` service with `return_response` (14 days, every 10 min). To-do lists: `todo/item/subscribe`, checking off with `todo.update_item`, adding with `todo.add_item` (`item` = text).
- The app gets the texts for states through HA's `frontend/get_translations` (`category: entity_component`, only the domains of the views, in the TV's language).
- The app ignores unknown `type` values ("update needed"), so new display types don't break older app versions.
- Options only contain lists, no dictionaries with entity IDs as keys: the app decodes keys from snake_case to camelCase.

### Stored type `rooms` (HA only)

The integration stores "Rooms (from areas)" as `rooms` with `areas` (empty = all, sorted by floor and name), `domains`, `chips`, `columns`. It goes to the TV as a regular `dashboard`: one section per area with its entities (the entity's own area or its device's; without disabled, hidden, configuration and diagnostic entities), in the order thermostat, light, switch, fan, cover, lock, media, camera, scene. When areas, devices or entities change, the integration sends `config` again (batched after 2 s). The app does not know `rooms`.

### View `dashboard`

- `chips`: compact status indicators at the top (people, doors/windows, locks, alarm …), not controllable.
- `sections`: sections with an optional `title` and `entities`, in this order. The view's own `entities` stays empty.
- `columns`: number of grid columns (4–6, default 4).
- The app picks the card by domain:

| Domain | Card | Size (columns × rows) |
|---|---|---|
| `climate` | Thermostat: current/target, mode; press opens the controls | 2 × 2 |
| `weather` | Weather with forecast (`weather/subscribe_forecast`, daily, otherwise hourly) | 2 × 2 |
| `camera` | Still image through `entity_picture`, reloaded regularly; press = full screen (live stream) | 2 × 2 |
| `calendar` | Next events by day; press = two weeks | 2 × 2 |
| `todo` | Open items; press = list to check off and add items (completed items stay hidden) | 2 × 2 |
| `media_player` | Cover, title, artist; press = play/pause, long press = buttons and volume | 2 × 1 |
| `sensor` with a numeric value | Value with the history of the last 24 h (`history/history_during_period`) | 2 × 1 |
| `scene` | Pill bar above the section | – |
| all others | Tile as in `tiles`; long press = finer control (light, cover, fan, lock) | 1 × 1 |

## 3. From HA

- Action `homecanvas.show_view` (device + title or ID of the view)
- Entity `notify.<tv-name>` for `notify.send_message`

Both only work while the app is open on the Apple TV (tvOS limitation).

## Energy flow signs

Grid: positive = import. Battery: positive = discharging. Unit W or kW.
