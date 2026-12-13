"""Apply browser access rules only to the authenticated bouldering namespace."""

from urllib.parse import urlsplit

from starlette.middleware.cors import CORSMiddleware
from starlette.types import ASGIApp, Receive, Scope, Send

PREFIX = "/api/v1/bouldering"


def parse_origins(raw: str) -> list[str]:
    origins = []
    for entry in raw.split(","):
        origin = entry.strip()
        if not origin:
            continue
        url = urlsplit(origin)
        if (
            url.scheme not in {"http", "https"}
            or not url.hostname
            or url.username is not None
            or origin != f"{url.scheme}://{url.netloc}"
            or "*" in origin
            or "\\" in origin
            or any(ch.isspace() for ch in origin)
            or url.netloc.endswith(":")
            or url.port == 0
        ):
            raise ValueError("BOULDERING_CORS_ORIGINS requires exact HTTP(S) origins")
        origins.append(origin)
    return origins


class BoulderingCORS:
    def __init__(self, app: ASGIApp, origins: list[str]):
        self.app = app
        self.cors = CORSMiddleware(
            app,
            allow_origins=origins,
            allow_methods=["GET", "POST"],
            allow_headers=["X-API-Key", "Content-Type"],
            allow_credentials=False,
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send):
        if scope["type"] == "http" and scope["path"].startswith(PREFIX + "/"):
            await self.cors(scope, receive, send)
        else:
            await self.app(scope, receive, send)
