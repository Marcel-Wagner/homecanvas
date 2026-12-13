"""Pairing between an Apple TV and Home Assistant.

The TV has no browser, so the normal OAuth login is not possible. Instead:

1. TV  -> POST /api/homecanvas/pair/start  -> gets a 6-digit code + a secret
2. User enters the code in the HomeCanvas config flow (authenticated admin)
3. TV  -> POST /api/homecanvas/pair/poll (device_id + secret) -> access token

The token is handed out exactly once and is never stored by the integration.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import hmac
import secrets
import time

from aiohttp import web
import voluptuous as vol

from homeassistant.components.http import HomeAssistantView
from homeassistant.core import HomeAssistant, callback

from .const import DOMAIN, MAX_PENDING_PAIRINGS, PAIRING_TTL

START_SCHEMA = vol.Schema(
    {
        vol.Required("device_id"): vol.All(str, vol.Length(min=8, max=64)),
        vol.Required("device_name"): vol.All(str, vol.Length(min=1, max=64)),
    }
)
POLL_SCHEMA = vol.Schema(
    {
        vol.Required("device_id"): vol.All(str, vol.Length(min=8, max=64)),
        vol.Required("secret"): vol.All(str, vol.Length(min=16, max=128)),
    }
)


def _hash(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


@dataclass
class PendingPairing:
    """A TV that is waiting for the user to enter its code."""

    code: str
    device_id: str
    device_name: str
    secret_hash: str
    expires: float
    access_token: str | None = None


@dataclass
class PairingManager:
    """In-memory store of running pairings."""

    pending: dict[str, PendingPairing] = field(default_factory=dict)  # by device_id

    @callback
    def _purge(self) -> None:
        now = time.monotonic()
        for device_id in [k for k, p in self.pending.items() if p.expires < now]:
            del self.pending[device_id]

    @callback
    def start(self, device_id: str, device_name: str) -> tuple[PendingPairing, str] | None:
        """Start a pairing. Returns None when too many pairings are running."""
        self._purge()
        self.pending.pop(device_id, None)
        if len(self.pending) >= MAX_PENDING_PAIRINGS:
            return None
        used = {p.code for p in self.pending.values()}
        while (code := f"{secrets.randbelow(1_000_000):06d}") in used:
            pass
        secret = secrets.token_urlsafe(32)
        pairing = PendingPairing(
            code=code,
            device_id=device_id,
            device_name=device_name,
            secret_hash=_hash(secret),
            expires=time.monotonic() + PAIRING_TTL,
        )
        self.pending[device_id] = pairing
        return pairing, secret

    @callback
    def by_code(self, code: str) -> PendingPairing | None:
        """Find a pairing that still waits for its code."""
        self._purge()
        for pairing in self.pending.values():
            if pairing.access_token is None and hmac.compare_digest(pairing.code, code):
                return pairing
        return None

    @callback
    def poll(self, device_id: str, secret: str) -> tuple[str, str | None]:
        """Return (status, token). The token is delivered once."""
        self._purge()
        pairing = self.pending.get(device_id)
        if pairing is None or not hmac.compare_digest(pairing.secret_hash, _hash(secret)):
            return "unknown", None
        if pairing.access_token is None:
            return "pending", None
        del self.pending[device_id]
        return "ready", pairing.access_token


@callback
def get_manager(hass: HomeAssistant) -> PairingManager:
    """Return the pairing manager, creating it and its HTTP views once."""
    data = hass.data.setdefault(DOMAIN, {})
    if "pairing" not in data:
        data["pairing"] = PairingManager()
        hass.http.register_view(PairStartView)
        hass.http.register_view(PairPollView)
    return data["pairing"]


class PairStartView(HomeAssistantView):
    """TV asks for a pairing code."""

    url = "/api/homecanvas/pair/start"
    name = "api:homecanvas:pair:start"
    requires_auth = False

    async def post(self, request: web.Request) -> web.Response:
        hass: HomeAssistant = request.app["hass"]
        try:
            body = START_SCHEMA(await request.json())
        except (ValueError, vol.Invalid):
            return self.json_message("invalid request", 400)
        result = get_manager(hass).start(body["device_id"], body["device_name"])
        if result is None:
            return self.json_message("too many pairings in progress", 429)
        pairing, secret = result
        return self.json(
            {"code": pairing.code, "secret": secret, "expires_in": PAIRING_TTL}
        )


class PairPollView(HomeAssistantView):
    """TV asks whether the user has entered the code yet."""

    url = "/api/homecanvas/pair/poll"
    name = "api:homecanvas:pair:poll"
    requires_auth = False

    async def post(self, request: web.Request) -> web.Response:
        hass: HomeAssistant = request.app["hass"]
        try:
            body = POLL_SCHEMA(await request.json())
        except (ValueError, vol.Invalid):
            return self.json_message("invalid request", 400)
        status, token = get_manager(hass).poll(body["device_id"], body["secret"])
        if status == "unknown":
            return self.json_message("unknown or expired pairing", 404)
        payload: dict[str, str] = {"status": status}
        if token is not None:
            payload["access_token"] = token
        return self.json(payload)
