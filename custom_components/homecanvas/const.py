"""Constants for HomeCanvas."""

DOMAIN = "homecanvas"
PROTOCOL_VERSION = 1

CONF_DEVICE_ID = "device_id"
CONF_USER_ID = "user_id"
CONF_REFRESH_TOKEN_ID = "refresh_token_id"
CONF_VIEWS = "views"
CONF_CODE = "code"

VIEW_TILES = "tiles"
VIEW_AMBIENT = "ambient"
VIEW_ENERGY = "energy"
VIEW_DASHBOARD = "dashboard"
VIEW_ROOMS = "rooms"  # stored only; sent to the TV as a dashboard (see rooms.py)
VIEW_TYPES = [VIEW_TILES, VIEW_DASHBOARD, VIEW_ROOMS, VIEW_AMBIENT, VIEW_ENERGY]
DASHBOARD_SECTIONS = 6  # form slots; empty ones are dropped

PAIRING_TTL = 600  # seconds a pairing code stays valid
MAX_PENDING_PAIRINGS = 5
TOKEN_LIFETIME_DAYS = 3650

SIGNAL_CONFIG = "homecanvas_config_{}"
SIGNAL_SHOW_VIEW = "homecanvas_show_view_{}"
SIGNAL_NOTIFY = "homecanvas_notify_{}"
SIGNAL_CAMERA = "homecanvas_camera_{}"
