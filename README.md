# HomeCanvas for Apple TV

Home Assistant integration for **HomeCanvas**, a free Apple TV app that shows your home on the big screen: dashboards, rooms built from your areas, cameras, calendars, to-do lists, energy flow and a doorbell picture, all controlled with the Siri Remote.

The integration pairs each Apple TV with a short code and is where you decide what the TV shows. It is an integration, not an add-on, so it works with every installation type (OS, Container, Core, Supervised).

Get the app: <https://apps.apple.com/app/homecanvas-dashboard/id6845816212> (App Store, Apple TV, tvOS 17 or later)

Setup guide with screenshots: <https://homecanvas.marcel-wagner.dev/en/setup/> (German: <https://homecanvas.marcel-wagner.dev/de/einrichtung/>)

## Installation

Requires Home Assistant 2025.1 or later.

- **Home Assistant 2026.11 or later:** Settings → Marketplace, search for *HomeCanvas* and download it. If it isn't listed yet, add `https://github.com/Marcel-Wagner/homecanvas` under ⋮ → Custom repositories as type *Integration*.
- **Older versions:** the same through HACS.
- **By hand:** copy `custom_components/homecanvas` to `/config/custom_components/`.

Then restart Home Assistant.

## Pairing

1. Open HomeCanvas on the Apple TV and pick your server. The TV shows a six-digit code.
2. In Home Assistant: Settings → Devices & services → Add integration → HomeCanvas, enter the code.

Each Apple TV becomes its own device with its own views. Pairing creates a Home Assistant user for that TV with a long-lived token; the token is stored only in the Apple TV's Keychain. Pairing a disconnected Apple TV again keeps its views.

## Views

Settings → Devices & services → HomeCanvas → **Configure** on the Apple TV: add, edit, move and remove views. Each view is a tab on the TV; changes show up right away while the app is open.

| Display type | What it shows |
|---|---|
| Dashboard | Status chips at the top and up to six sections; each entity gets a card that suits its domain |
| Rooms (from areas) | One section per area in floor order, kept up to date as devices and areas change |
| Tile grid | Equal tiles to switch lights, switches, scenes and more |
| Ambient | Large clock, weather and a few readings, with burn-in protection |
| Energy flow | Solar, grid (positive = import), battery (positive = discharging), state of charge, home |

Appliance status sensors (washing machine, dishwasher, dryer) show “running until 14:30” when the same device has a finish or remaining time sensor; the integration finds it by itself.

## Actions and notifications

These reach the TV only while HomeCanvas is open; tvOS doesn't let apps draw over other apps.

- `homecanvas.show_camera` – shows a camera in the bottom right corner with a title and message, for 5–300 seconds (default 30). Made for doorbells.
- `homecanvas.show_view` – switches the TV to a view, given by its title or ID.
- A notify entity per Apple TV, for `notify.send_message` with title and message.

```yaml
action: homecanvas.show_camera
data:
  device_id: <your Apple TV>
  entity_id: camera.front_door
  title: Doorbell
  message: Someone is at the front door.
  duration: 30
```

## Privacy

The integration talks only to the HomeCanvas app on your own network or through your own address. There are no servers of the developer in between, no account and no tracking.

<!-- ha-marketplace:exclude-start -->
## Development

The protocol between the integration and the app is described in [`docs/protocol.md`](docs/protocol.md).

```bash
python3 -m venv .venv && .venv/bin/pip install pytest-homeassistant-custom-component
.venv/bin/python -m pytest
```

The repository follows the Home Assistant Marketplace layout: one integration in `custom_components/homecanvas/`, `hacs.json` and this README in the root, brand images in `custom_components/homecanvas/brand/` (`icon.png` 256 px, `icon@2x.png` 512 px), finished translations in `translations/`. GitHub Actions run hassfest and the HACS validation on every push.

Releasing a version:

1. Set `version` in `manifest.json` and add the entry to `CHANGELOG.md`.
2. Push and wait until both validation workflows pass.
3. Publish a full GitHub release (not just a tag) whose tag is the version, e.g. `0.3.0`. The Marketplace offers the latest release as the update.

The app warns when the installed integration is older than the version it expects.
<!-- ha-marketplace:exclude-end -->

## License

MIT, see [`LICENSE`](LICENSE). This covers the integration only; the HomeCanvas app for Apple TV is not part of this repository.

HomeCanvas is an independent project and not affiliated with Home Assistant, the Open Home Foundation or Nabu Casa.
