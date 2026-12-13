# HomeCanvas-Protokoll (Version 1)

Zwischen der Home-Assistant-Integration `homecanvas` und der tvOS-App.

## 1. Kopplung (ohne Login)

| Schritt | Aufruf | Antwort |
|---|---|---|
| TV startet | `POST /api/homecanvas/pair/start` `{device_id, device_name}` | `{code, secret, expires_in}` |
| Nutzer gibt `code` im HA-Dialog „HomeCanvas hinzufügen“ ein | – | Integration legt pro TV einen eigenen Nicht-Admin-Benutzer und ein Langzeit-Token an |
| TV fragt alle 3 s | `POST /api/homecanvas/pair/poll` `{device_id, secret}` | `{status: "pending"}` oder einmalig `{status: "ready", access_token}` |

- Code: 6 Ziffern, 10 Minuten gültig, höchstens 5 gleichzeitige Kopplungen.
- Das Token wird genau einmal ausgeliefert und in HA nicht gespeichert.
- Antwort 404 auf `start` = Integration nicht installiert → App bietet Token-Eingabe an.
- TV entfernen in HA löscht Benutzer und Token.
- Der Benutzer ist nicht „nur lokal“: Das TV darf HA auch über eine Domain oder einen Reverse Proxy erreichen. Ältere Kopplungen werden beim Laden umgestellt.
- `start` ist ohne Login erreichbar, auch über eine öffentliche Domain. Ein Token gibt es nur gegen das geheime `secret` des TVs und nachdem ein Admin den Code in HA eingegeben hat.

## 2. Laufender Betrieb (normale HA-WebSocket-API, `/api/websocket`)

`{"type": "homecanvas/subscribe", "device_id": "..."}` liefert Ereignisse:

```json
{"type": "config", "config": {
  "version": 1,
  "device": {"id": "tv-…", "name": "Wohnzimmer"},
  "views": [
    {"id": "a1b2c3d4", "type": "tiles", "title": "Licht",
     "entities": ["light.sofa"], "options": {"columns": 4}},
    {"id": "…", "type": "ambient", "title": "Ambient",
     "entities": ["sensor.aussen"], "options": {"show_clock": true, "weather_entity": "weather.home"}},
    {"id": "…", "type": "energy", "title": "Energie", "entities": [],
     "options": {"solar_power": "sensor.pv", "grid_power": "…", "battery_power": "…",
                 "battery_soc": "…", "home_power": "…"}},
    {"id": "…", "type": "dashboard", "title": "Wohnzimmer", "entities": [],
     "options": {"columns": 4,
                 "chips": ["person.anna", "binary_sensor.haustuer"],
                 "sections": [
                   {"title": "Klima", "entities": ["climate.wohnzimmer", "weather.home", "sensor.aussen"]},
                   {"title": "Licht", "entities": ["light.sofa", "scene.kino"]}]}}
  ],
  "companions": [
    {"entity_id": "sensor.waschmaschine_zustand", "finish": "sensor.waschmaschine_fertigstellungszeit"}
  ]}}
{"type": "show_view", "view_id": "a1b2c3d4"}
{"type": "notification", "title": "Klingel", "message": "Jemand ist an der Tür"}
{"type": "camera", "entity_id": "camera.haustuer", "title": "Klingel", "message": null, "duration": 30}
```

- `camera` kommt von der Aktion `homecanvas.show_camera` (`device_id`, `entity_id`, optional `title`, `message`, `duration` 5–300 s, Standard 30). Die App zeigt die Kamera unten rechts, ohne den Fokus zu nehmen, und schließt sie nach `duration`. Standbilder holt sie über `/api/camera_proxy/<entity_id>` mit dem Token im Header, das Livebild wie im Vollbild über `camera/stream`.

- `config` kommt sofort und bei jeder Änderung im Optionsdialog.
- `companions` (ab Integration 0.3.0, fehlt bei älteren): Zu einem Statussensor aus den Ansichten (Text-Zustand, keine Zahl) der Sensor desselben Geräts mit der Fertigzeit, z. B. von Waschmaschine, Spülmaschine oder Trockner. Gesucht wird ein Sensor mit `device_class` `timestamp` (Fertigzeit, bevorzugt) oder `duration` (Restzeit) und einem Wort wie „finish“, „remaining“, „fertig“, „rest“, „verbleib“ in ID oder Namen. Die App abonniert ihn mit und zeigt „läuft bis 14:30“. Ändern sich Geräte oder Entitäten, kommt `config` neu, wenn sich dadurch etwas ändert.
- Zustände holt die App über HAs `subscribe_entities` nur für die Entitäten der Ansichten und deren `companions`.
- Schalten über `call_service`.
- Abgelehntes Token (`auth_invalid` oder HTTP 401): Die App hört sofort auf und geht zur Kopplung. Anfragen mit Token (Bilder) schickt sie nur, solange der WebSocket angemeldet ist. HA zählt jedes abgelehnte Token als Fehlanmeldung und sperrt sonst die Adresse des TVs (`ip_ban_enabled`).
- Kamera-Vollbild über HAs `camera/stream` (`format: hls`); die Adresse enthält HAs eigenes kurzlebiges Stream-Token, kein Zugriffstoken.
- Versionen: `ha_version` aus `auth_ok`; die Integrationsversion liest die App mit HAs `manifest/get` (`integration: homecanvas`, auch ohne Admin-Rechte).
- Kalender: HAs Dienst `calendar.get_events` mit `return_response` (14 Tage, alle 10 min). To-do-Listen: `todo/item/subscribe`, Abhaken über `todo.update_item`, Hinzufügen über `todo.add_item` (`item` = Text).
- Texte für Zustände holt die App über HAs `frontend/get_translations` (`category: entity_component`, nur die Domains der Ansichten, Sprache des TVs).
- Unbekannte `type`-Werte ignoriert die App („Update nötig“), damit neue Darstellungsformen alte App-Versionen nicht brechen.
- Optionen enthalten nur Listen, keine Wörterbücher mit Entitäts-IDs als Schlüssel: Die App dekodiert Schlüssel von snake_case in camelCase.

### Gespeicherter Typ `rooms` (nur in HA)

Die Integration speichert „Räume (aus Bereichen)“ als `rooms` mit `areas` (leer = alle, nach Etage und Name), `domains`, `chips`, `columns`. An das TV geht sie als normales `dashboard`: ein Abschnitt je Bereich mit dessen Entitäten (eigener Bereich oder der des Geräts; ohne deaktivierte, versteckte, Konfigurations- und Diagnose-Entitäten), Reihenfolge Thermostat, Licht, Schalter, Ventilator, Rollladen, Schloss, Medien, Kamera, Szene. Ändern sich Bereiche, Geräte oder Entitäten, schickt die Integration `config` neu (gebündelt nach 2 s). Die App kennt `rooms` nicht.

### Ansicht `dashboard`

- `chips`: kompakte Statusanzeigen oben (Personen, Türen/Fenster, Schlösser, Alarm …), nicht bedienbar.
- `sections`: Abschnitte mit optionalem `title` und `entities`, in dieser Reihenfolge. `entities` der Ansicht bleibt leer.
- `columns`: Spaltenzahl des Rasters (4–6, Standard 4).
- Die App wählt die Karte nach Domain:

| Domain | Karte | Größe (Spalten × Zeilen) |
|---|---|---|
| `climate` | Thermostat: Ist/Soll, Modus; Druck öffnet die Bedienung | 2 × 2 |
| `weather` | Wetter mit Vorhersage (`weather/subscribe_forecast`, täglich, sonst stündlich) | 2 × 2 |
| `camera` | Standbild über `entity_picture`, regelmäßig neu geladen; Druck = Vollbild (Livestream) | 2 × 2 |
| `calendar` | Nächste Termine nach Tag; Druck = zwei Wochen | 2 × 2 |
| `todo` | Offene Einträge; Druck = Liste zum Abhaken und Hinzufügen (erledigte bleiben ausgeblendet) | 2 × 2 |
| `media_player` | Cover, Titel, Interpret; Druck = Play/Pause, langer Druck = Tasten und Lautstärke | 2 × 1 |
| `sensor` mit Zahlenwert | Wert mit Verlauf der letzten 24 h (`history/history_during_period`) | 2 × 1 |
| `scene` | Pillen-Leiste über dem Abschnitt | – |
| alle anderen | Kachel wie in `tiles`; langer Druck = feinere Steuerung (Licht, Rollladen, Ventilator, Schloss) | 1 × 1 |

## 3. Von HA aus

- Aktion `homecanvas.show_view` (Gerät + Titel oder ID der Ansicht)
- Entität `notify.<tv-name>` für `notify.send_message`

Beides wirkt nur, solange die App auf dem Apple TV geöffnet ist (tvOS-Grenze).

## Vorzeichen Energiefluss

Netz: positiv = Bezug. Speicher: positiv = Entladen. Einheit W oder kW.
