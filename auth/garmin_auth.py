from pathlib import Path

from dotenv import load_dotenv
from garminconnect import Garmin

from auth.session import protect_refresh, token_path
from core.errors import GarminAuthError

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
TOKEN_STORE_PATH = token_path(ROOT)


def _normalize_tokenstore_path(path: Path) -> Path:
    if path.suffix == ".json":
        return path
    return path / "garmin_tokens.json"


def _resolve_tokenstore_path() -> Path:
    candidate = _normalize_tokenstore_path(TOKEN_STORE_PATH)
    if candidate.exists():
        return candidate

    raise GarminAuthError(
        "Garmin token file not found at "
        + str(candidate)
        + ". Run make auth-init on the MacBook or set TOKEN_STORE_PATH."
    )


def get_garmin_client() -> Garmin:
    tokenstore = str(_resolve_tokenstore_path())
    try:
        client = Garmin()
        if hasattr(client, "client"):
            protect_refresh(client, Path(tokenstore))
        client.login(tokenstore)
        return client
    except Exception as exc:
        raise GarminAuthError(
            "Failed to authenticate with Garmin token store"
        ) from exc
