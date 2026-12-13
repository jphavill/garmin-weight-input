# Agent Notes

- Always activate the project virtual environment before running Python tooling:
  - `source .venv/bin/activate`

## Routine project commands

Run `make format-backend` to apply Ruff's safe fixes. Run `./scripts/flow test` for local release checks.
Dev and prod releases use local checks on the Mac before contacting the deployment host.
Use `make check-release RELEASE_ENV=prod` to run the production checks locally. Stage intended files, then use
`./scripts/flow publish -m "message"` to commit and push, or
`./scripts/flow release-dev -m "message"` to apply Ruff fixes, test locally, push, deploy to dev, and verify in Odin.
Use `./scripts/flow deploy-dev <ref>` for a published commit. For verification alone,
use `./scripts/flow verify dev <ref>` or `./scripts/flow verify prod <ref>`.
Report the single result line. On failure, read the tail of the reported log.

Keep generated credentials on their target host. Production releases require an explicit request and passing frontend and backend tests.

## Test validation

- Use the test suite to validate changes after implementation.
- Run tests from the project root with the virtual environment activated:
  - `source .venv/bin/activate`
  - `pytest -q`

## Everyday development on the Mac

From the repository root, activate `.venv` and run `make local` for FastAPI with automatic reload.
Open http://127.0.0.1:18002/analytics/ for Angular, /docs for FastAPI and check `/health`.
Use Node 22 and npm. Run `make frontend-dev` for live reload at http://127.0.0.1:4202/
and `make check-release` for pytest, Vitest and a production build.
The bouldering database is local SQLite. Use make live-dev for remote previews and make deploy-dev REF=<commit> to return to a release. Keep credentials, data and backups on their own hosts.
API calls can modify the real Garmin account. Use mocks for tests.

Keep the launcher running while editing. Use `make local-status` to check readiness and
`make local-restart` after dependency or build configuration changes. Stop with Ctrl+C or `make local-stop`.

## Shared tooling

Implement shared development behavior in `~/homelab-platform`. For changes to files across apps,
update the canonical `fullstack-app-template` and add a versioned migration in `homelab-platform/upgrades.py`.
From the platform directory, check `./appctl template-status` and preview `./appctl upgrade --all --dry-run`
before applying upgrades. Preserve project-specific commands and release checks.

## Garmin authentication

- Manage independent local, dev and prod sessions from the MacBook. Activate
  the venv first. Use `make auth-status` for all targets or append `ENV=dev`,
  `ENV=prod` or `ENV=local` to any auth command. These commands contact live
  Garmin. Mock Garmin and SSH in tests.
- `make auth-init` provisions missing sessions only. `make auth-refresh`
  forces renewal using each environment's own refresh token. After confirmed
  rejection, use `make auth-reauth ENV=dev` (or the affected environment).
  Fresh logins and MFA happen interactively on the MacBook only.
- Keep GARMIN_EMAIL and GARMIN_PASSWORD in the MacBook's private .env only.
  Use GARMIN_DEV_SSH (default d) and GARMIN_PROD_SSH (explicit verified alias)
  with optional GARMIN_DEV_CONTAINER and GARMIN_PROD_CONTAINER overrides.
  Never guess a production target. See README for remote prerequisites.
- Preserve ./data mounted at /app/data across deployments. Never copy a shared
  refresh token across environments, sync the entire data directory, log
  credentials, or run login as a deploy step. Use auth/session.py for locked
  atomic writes. Review its private client hooks when upgrading garminconnect.
- A device-local Codex check runs `make auth-status` daily at 08:00 Halifax
  time. Status can renew expiring tokens. Investigate SSH, mount, and provider
  errors before replacing sessions. Never automate MFA or forced reauth.
