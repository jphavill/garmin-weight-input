# Agent Notes

- Always activate the project virtual environment before running Python tooling:
  - `source .venv/bin/activate`

## Test validation

- Use the test suite to validate changes after implementation.
- Run tests from the project root with the virtual environment activated:
  - `source .venv/bin/activate`
  - `pytest -q`

## Everyday development on the Mac

From the repository root, activate `.venv` and run `make local` for FastAPI with automatic reload.
Open http://127.0.0.1:18002/docs and check `/health`. Logs stream in the foreground.
This API has no Angular frontend, local database or managed remote preview.
Authenticated calls can modify the real Garmin account. Use mocks for tests.

Keep the launcher running while editing. Use `make local-status` to check readiness and
`make local-restart` after dependency or build configuration changes. Stop with Ctrl+C or `make local-stop`.

## Shared tooling

Implement shared development behavior in `~/homelab-platform`. For changes to files across apps,
update the canonical `fullstack-app-template` and add a versioned migration in `homelab-platform/upgrades.py`.
From the platform directory, check `./appctl template-status` and preview `./appctl upgrade --all --dry-run`
before applying upgrades. Preserve project-specific commands and release checks.
