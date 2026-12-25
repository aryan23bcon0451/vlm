"""What changes when SeedGround runs on a server (Render) instead of on the user's own computer."""
import os

from . import db  # loads .env first

# Render sets RENDER_EXTERNAL_HOSTNAME by itself. SEEDGROUND_HOST adds your own domains, separated by commas.
HOSTS = [h.strip().lower() for v in ("RENDER_EXTERNAL_HOSTNAME", "SEEDGROUND_HOST") for h in os.environ.get(v, "").split(",") if h.strip()]
ONLINE = bool(HOSTS or os.environ.get("RENDER"))
# Without a disk, as on Render's free plan, files vanish whenever the server sleeps or restarts.
TEMPORARY = ONLINE and not os.path.ismount(db.DATA)
THREADS = max(1, int(os.environ.get("SEEDGROUND_THREADS") or 4))  # photos handled at once; fewer needs less memory

HEADERS = [(b"strict-transport-security", b"max-age=31536000"), (b"x-frame-options", b"DENY"),
           (b"x-content-type-options", b"nosniff"), (b"referrer-policy", b"same-origin")]


def check(login):
    """Online, a missing setting must stop the app: without a login anybody could open the data."""
    if ONLINE and not login:
        raise RuntimeError("SeedGround does not run online without sign-in. Set both SEEDGROUND_DB_URL (the Supabase \"Session pooler\" address, "
                           "with your database password in it) and SEEDGROUND_STORAGE_KEY (a Supabase secret key).")


def client_ip(request):
    """Used only to slow down password guessing. Render's proxy puts the visitor's address first."""
    if ONLINE:
        return request.headers.get("x-forwarded-for", "").split(",")[0].strip()[:60] or "unknown"
    return request.client.host if request.client else "unknown"


class Outer:
    """Answers the host's health check, whatever name it is addressed to, and adds security headers online.
    The check leaves out the database, so an outage there does not make Render restart the app again and again."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        if scope["path"] == "/healthz":
            await send({"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"text/plain")]})
            return await send({"type": "http.response.body", "body": b"ok"})

        async def add(message):
            if ONLINE and message["type"] == "http.response.start":
                message = {**message, "headers": [*message.get("headers", []), *HEADERS]}
            await send(message)
        await self.app(scope, receive, add)
