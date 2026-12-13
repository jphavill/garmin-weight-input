#!/usr/bin/env python3
"""Initial authentication script to generate Garmin session tokens."""

import os
import sys
from getpass import getpass
from tempfile import TemporaryDirectory
from pathlib import Path

from dotenv import load_dotenv
from garminconnect import Garmin

DATA_DIR = Path(__file__).parent / "data"
TOKEN_STORE_DIR = DATA_DIR / "garmin_tokens"
TOKEN_STORE_FILE = TOKEN_STORE_DIR / "garmin_tokens.json"


def main():
    load_dotenv()

    email = os.getenv("GARMIN_EMAIL")
    password = os.getenv("GARMIN_PASSWORD")

    if not email or not password:
        print("Error: GARMIN_EMAIL and GARMIN_PASSWORD must be set in .env")
        sys.exit(1)

    print("Starting a fresh Garmin login. Enter the new code if prompted.")
    TOKEN_STORE_DIR.mkdir(parents=True, exist_ok=True)

    try:
        client = Garmin(email, password, prompt_mfa=lambda: getpass("MFA code: ").strip())
        # Garmin tries existing tokens first and may write before profile validation.
        # Isolate this login until both profile and settings have been verified.
        with TemporaryDirectory(dir=TOKEN_STORE_DIR) as folder:
            client.login(folder)
            candidate = Path(folder) / TOKEN_STORE_FILE.name
            if not candidate.is_file() or not candidate.stat().st_size:
                sys.exit("Garmin did not save a new session. Existing tokens unchanged.")
            candidate.chmod(0o600)
            candidate.replace(TOKEN_STORE_FILE)
    except Exception as exc:
        sys.exit(f"Authentication failed ({type(exc).__name__}): {exc}. Existing tokens unchanged.")

    print(f"Garmin tokens saved to {TOKEN_STORE_FILE}")
    print("You can now start the container.")


if __name__ == "__main__":
    main()
