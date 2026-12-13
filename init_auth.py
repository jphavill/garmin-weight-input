#!/usr/bin/env python3
"""Initial authentication script to generate Garmin session tokens."""

import os
import sys
from getpass import getpass
from pathlib import Path
from tempfile import TemporaryDirectory

from dotenv import load_dotenv
from garminconnect import Garmin

from auth.session import locked, replace, token_path

load_dotenv()
TOKEN_STORE_FILE = token_path(Path(__file__).resolve().parent)
TOKEN_STORE_DIR = TOKEN_STORE_FILE.parent


def fresh_session():
    email = os.getenv("GARMIN_EMAIL")
    password = os.getenv("GARMIN_PASSWORD")
    if not email or not password:
        raise RuntimeError("Missing MacBook credentials")
    print("Starting a fresh Garmin login. Enter the new code if prompted.")
    client = Garmin(email, password, prompt_mfa=lambda: getpass("MFA code: ").strip())
    with TemporaryDirectory() as folder:
        client.login(folder)
        data = (Path(folder) / "garmin_tokens.json").read_bytes()
        if not data:
            raise RuntimeError("Empty session")
        return data


def main():
    try:
        data = fresh_session()
        with locked(TOKEN_STORE_FILE):
            replace(TOKEN_STORE_FILE, data)
    except Exception:
        sys.exit("Login failed. Check GARMIN_EMAIL, GARMIN_PASSWORD and MFA.")
    print(f"Garmin tokens saved to {TOKEN_STORE_FILE}")


if __name__ == "__main__":
    main()
