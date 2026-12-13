# Garmin Weight Input API

FastAPI service for Garmin weight logging, hike-to-ruck conversion, shoe wear and read-only bouldering analytics.

## Setup

1. On the MacBook, copy `.env.example` to `.env` and add your Garmin credentials:
   ```bash
   cp -n .env.example .env
   # Edit .env with your GARMIN_EMAIL and GARMIN_PASSWORD
   ```

2. Initial authentication (run this locally before starting the container):
   ```bash
   source .venv/bin/activate
   .venv/bin/python -m pip install -r requirements.txt
   make auth-init ENV=local
   ```
   - Initial login uses `python-garminconnect` mobile SSO auth and may prompt for MFA.
   - Tokens are stored at `data/garmin_tokens/garmin_tokens.json`.
   - Optional override: set `TOKEN_STORE_PATH` in `.env`.

3. Configure bouldering if needed, then follow the [Docker deployment instructions](#docker-deployment).
   For local Mac development run `make local` after activating the project environment.
   The local API listens on 127.0.0.1:18002. Compose publishes port 8002.
   The default timezone is America/Halifax.

## Bouldering dashboard

Apply the bouldering database migrations
as described below. Use Node 22 and npm for local frontend builds.

```bash
source .venv/bin/activate
make local
```

Open [Crux](http://127.0.0.1:18002/analytics/). The dashboard opens directly.
The dashboard and API rely on your private network for access. Anyone who
can reach the server can read analytics and raw review records, start syncs,
and use the existing Garmin write routes. Only the server talks to Garmin,
using the session saved by `make auth-init ENV=local`. Compose serves
the same dashboard at [port 8002](http://127.0.0.1:8002/analytics/).
Keep access private. The existing API docs remain at `/docs`.

- `make local` and `make local-restart` build Angular before invoking the
  homelab launcher. Use `make local-status`, `make local-logs` and `make local-stop`
  to manage FastAPI. A standalone API without a frontend build still works.
- For live Angular reload, run `make frontend-dev` in a second terminal and
  open http://127.0.0.1:4202/. The development proxy uses the local API.
  Run `make frontend` to refresh the bundle served by FastAPI.
- `make test` runs pytest and Vitest. `make check-release` also compiles the dashboard.
- The UI aggregates daily trends by Halifax date. History dates bound recorded
  sessions. Empty dates cannot prove rest days. Period comparisons use recorded
  totals and require two elapsed ranges inside the observed history.
- Data management shows sync status and review summaries. Starting an
  incremental sync contacts Garmin. Refresh after the job completes.
  Set `BOULDERING_AUTO_SYNC=false` to disable the scheduled worker.

## Running tests

```bash
source .venv/bin/activate
pytest -q
```

## Usage

### Log weight
```bash
curl -X POST http://localhost:8002/weight \
  -H "Content-Type: application/json" \
  -d '{"weight": 78.1}'
```

### Convert latest hike to rucking
```bash
curl -X POST http://localhost:8002/hike-to-ruck \
  -H "Content-Type: application/json" \
  -d '{"pack_weight": 5.0}'
```

`/hike-to-ruck` behavior:

- Finds the latest Garmin activity.
- Requires the activity to be a hiking activity and started within the last 8 hours.
- Accepts `pack_weight` in kilograms and converts to grams before sending to Garmin.
- Uses one production update path: `PUT /activity-service/activity/{id}` on `connectapi` with a minimal payload.
- Updates activity type to `rucking` and sets `summaryDTO.beginPackWeight` to the converted grams value.
- Renames activity title by replacing `Hiking` with `Rucking` via explicit activity-name update.

Example success response:

```json
{
  "message": "Latest hiking activity converted to rucking",
  "activity_id": 22342784267,
  "old_type": "hiking",
  "new_type": "rucking",
  "pack_weight_grams": 5000,
  "original_activity_name": "Halifax Hiking",
  "new_activity_name": "Halifax Rucking",
  "garmin_activity_name_after_update": "Halifax Rucking",
  "update_method": "connectapi_put_minimal",
  "pack_weight": 5.0
}
```

### Shoe wear distance summary

`/shoe-wear` returns running, walking, and rucking distance totals (km) plus per-activity details for a date range.

```bash
curl "http://localhost:8002/shoe-wear?start_date=2026-01-01&end_date=2026-04-17"
```

`/shoe-wear` behavior:

- Requires `start_date` and `end_date` query params in `YYYY-MM-DD` format.
- Returns `400` if `start_date` is after `end_date`.
- Fetches Garmin activities for `running`, `walking`, and `hiking`.
- Applies local ruck classification to hiking activities and includes only classified rucks in the `rucking` bucket.
- Returns totals rounded to 2 decimals, activity counts, and normalized activity arrays.

Example success response:

```json
{
  "startDate": "2026-01-01",
  "endDate": "2026-01-31",
  "totals": {
    "totalKm": 42.35,
    "runningKm": 18.9,
    "walkingKm": 12.45,
    "ruckingKm": 11.0
  },
  "activityCounts": {
    "running": 5,
    "walking": 4,
    "rucking": 3
  },
  "activities": {
    "running": [
      {
        "activityId": 123,
        "activityName": "Morning Run",
        "startTimeLocal": "2026-01-03 07:12:01",
        "distanceKm": 5.25
      }
    ],
    "walking": [],
    "rucking": []
  }
}
```

### Health check
```bash
curl http://localhost:8002/health
```

## iOS Shortcuts Setup

1. Create a new Shortcut
2. Add "URL" action pointing to your server (e.g., `http://your-server:8002/weight`)
3. Add "Get Contents of URL" action:
   - Method: POST
   - Headers: `Content-Type: application/json`
   - Request Body: JSON Dictionary with `weight`
4. Use "Ask for Input" action to get weight from user

## Read-only bouldering diagnostics

After activation, use `make auth-init ENV=local` for a missing session or
`make auth-reauth ENV=local` for a rejected session. Complete MFA locally. Pause if Garmin rate-limits login.

```bash
source .venv/bin/activate
.venv/bin/python collect_bouldering.py --list
.venv/bin/python collect_bouldering.py
```

The default collects all bouldering sessions in the last 30 Halifax dates,
including today. To sample specific listed sessions, append `--id 123 --id 456`
with real IDs. The collector reads the date range and filters locally on
the provisional Garmin type key `bouldering`. If no sessions appear, verify
the type key before interpreting the result.

Each run saves a separate private directory under `data/bouldering/` with
the listing entry, typed splits, activity, split summaries and regular splits
per activity. These files can include personal information. Keep them local
and anonymize any test fixtures. No activities are modified. Authentication
may refresh local tokens. Detail calls are sequential with a two-second pause.
A request failure returns a nonzero exit code. Check errors.json in the run
directory for failed detail requests. After throttling, wait before collecting
remaining IDs. This diagnostic does not populate a database or run on a schedule.

## Import a bouldering archive offline

From the repository root, install dependencies and apply the database migration.
Replace RUN_DIRECTORY with the directory printed by the collector.

```bash
source .venv/bin/activate
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m alembic upgrade head
.venv/bin/python import_bouldering.py data/bouldering/RUN_DIRECTORY
```

The local database defaults to `data/bouldering.sqlite3`. Set `BOULDERING_DB`
to the same file path for migration and import if overriding it. Keep the
original archive directories in place. The database references those files
by run name and activity ID. Timestamps are UTC and durations are seconds.

Each activity commits independently. Reprocessing replaces its attempts
atomically. A run exits nonzero if any activity needs attention. Inspect
`bouldering_issues` for the archive, file, field path and reason. A rejected
session has no new analytics rows. A review session retains independently
valid attempts only. Use only ready sessions for complete session metrics.
If there is a previous ready copy, a malformed import preserves that copy.
Reprocessing a corrected activity clears its issues.

This importer works without Garmin credentials. It does not schedule jobs
or advance the live sync cursor.

## Bouldering synchronization

Apply the migration with `.venv/bin/python -m alembic upgrade head` after
activating the project environment. Docker applies migrations automatically at startup.
Use the same database path for migration and runtime. The default data directory
is already mounted by Compose.

Manual and scheduled sync both use the Garmin session stored by `make auth-init`.
To allow manual sync only, set `BOULDERING_AUTO_SYNC=false` and restart the
server. Local analytics remain available when the Garmin session expires.

While FastAPI runs, the scheduler checks every minute for a due incremental
sync. The first check is due after startup, then six hours after the latest
initial or incremental attempt. The worker reads Garmin and stores local
archives in data/bouldering. It never updates Garmin activities.

Trigger and inspect a job locally.

```bash
url=http://127.0.0.1:18002/api/v1/bouldering/sync
curl -X POST "$url"
curl "$url/status"
curl "$url/status?job_id=1"
```

POST returns HTTP 202 with a jobId. The optional JSON body selects a mode.
Dates are inclusive in America/Halifax.

| Mode | Date range | Behaviour |
|---|---|---|
| incremental (default) | Automatic | First 30 days, then last seven days or longer to cover gaps. Skips ready sessions. |
| initial | Automatic | Scan the last 30 days and skip ready sessions. |
| backfill | Explicit | Import missing sessions in 30-day windows. Repeat the same request to resume after interruption. |
| force | Explicit | Download matching sessions again, including ready ones. |
| full | Explicit | Force refresh and mark absent local sessions missing after a successful scan. Keep archives and rows. |

For example, to backfill a month, send the following request.

```bash
curl -H 'Content-Type: application/json' \
  -d '{"mode":"backfill","start_date":"2026-10-01","end_date":"2026-10-31"}' "$url"
```

Only one sync runs at once. A concurrent request gets 409. Status includes the
current window, counts, last success, and up to 50 redacted activity failures.
A partial job retains successful imports. Inspect bouldering_issues for parser
errors. A stale job becomes interrupted after 30 minutes without progress.
Retry explicit jobs manually. Incremental jobs retry on the next scheduled poll.
Transient calls get up to two retries. A Garmin throttle stops work and blocks
new jobs with 429 for at least six hours, respecting longer Retry-After headers.

## Bouldering analytics and review

These GET routes read local data only. Explore
the response schemas and examples in [FastAPI docs](http://127.0.0.1:18002/docs).

| Path under /api/v1/bouldering | Result |
|---|---|
| /sessions | Newest matching sessions first. Use limit (1–200, default 50) and offset (default 0). |
| /sessions/{activity_id} | Full session, summary and ordered attempts. Set include_climbs=false for summary only. |
| /summary | Attempt totals, send rate, completed grades, average attempts and elapsed and active seconds. |
| /trends | Session counts, durations, attempts and completed and failed counts per grade in each period. |
| /grade-distribution | Counts and send rate by numeric V grade, in ascending order. |
| /grade-progression | Completed sample size, maximum, mean, median, P75, P90 and sends at or above min_grade (default V5). |
| /calendar | One heatmap value per local date for a required year. |
| /metadata | Available history, observed grade and attempt fields, supported metrics and sync freshness. |
| /review | Unresolved issues with source, field path and reason. Supports activity_id, limit and offset. |
| /review/{issue_id} | Issue details and the associated private Garmin source document when available. |

For example, with the key exported in your shell, request weekly trends and monthly progression.

```bash
base=http://127.0.0.1:18002/api/v1/bouldering
curl "$base/trends?start_date=2026-11-13&end_date=2026-12-12&granularity=week&grades=V4,V5,V6"
curl "$base/grade-progression?granularity=month&min_grade=V5"
```

The session list, summary, trends and grade routes accept inclusive start_date and end_date
(YYYY-MM-DD), timezone (default America/Halifax), grades (comma-separated,
VB, V0 and V1 all select the combined V1 category), and outcome (all, completed or failed). Session detail also
accepts timezone. Without dates the API uses all matching history. Only ready
sessions contribute. A reimport that preserves an earlier validated session
leaves that version available while the newer issue awaits review.

- Analytics group VB, V0 and V1 as V1 when reading SQLite. This includes
  averages, charts and session details. Refresh the dashboard after updating
  the API to apply the rule to all history. The original grade remains in
  `gradeRaw`. Changes to how attempts are parsed or stored may require
  reprocessing the affected archives with the offline importer above.
- Each session belongs to its local start date, even across midnight. Full
  elapsed time is counted once per matching session. Active time sums only
  matching attempts. Rests are excluded from attempt counts.
- Send rates are fractions of all attempts in the selected grades before the
  outcome filter. Counts reflect that filter. Completed grades include repeats.
- Trends and progression accept day, week, month or year for granularity
  (default month). Weeks start Monday. The period start labels the calendar
  bucket, even when the query starts partway through it. Supply both dates
  to get zero-filled periods across an empty range.
- Grade averages and medians use numeric V indices. P75 and P90 use nearest
  rank. Undefined grade statistics and rates with no attempts are omitted.
- Review responses are private. The list includes scalar offending values
  when available. Use the issue ID to inspect the source. Missing or unsafe
  archive paths yield rawAvailable=false.

### Calendar and data coverage

```bash
curl "$base/calendar?year=2026&metric=total_attempts&grades=V4,V5"
curl "$base/metadata"
```

The calendar returns every day in the requested year (1900–2100), including
February 29 in leap years. Choose completed_climbs (default), failed_climbs,
total_attempts, session_count, duration_seconds or active_duration_seconds.
The optional timezone, grades and outcome filters use the same rules as trends.

A zero means no matching attempts in the local data. Check metadata before
interpreting zeros outside the imported history as rest days. The history
dates span the first and last ready sessions in the requested timezone.
They do not guarantee every intervening date was synchronized.

Metadata lists supported filters, metrics and scales even before the first
import. Observed grades and field counts cover validated attempts only.
Compare attemptsWithStartTime with totalAttempts to check timestamp coverage.
The lastImportedAt timestamp reflects local imports, including offline runs.
The sync section reports the latest Garmin job separately and stays idle
until a job runs. Dates without supporting data are omitted.

## Manage Garmin sessions from the MacBook

Activate the project venv and run these commands from the repository root.
Omitting ENV selects local, dev and prod in order. Each target reports
independently. A missing configuration or failed operation returns nonzero.

| Command | Effect |
| --- | --- |
| `make auth-status` | Check each session against Garmin and renew expiring tokens as needed |
| `make auth-init ENV=dev` | Provision a missing session, skipping an existing file |
| `make auth-refresh` | Force refresh and verify each session without rebuilding or restarting |
| `make auth-reauth ENV=prod` | Replace one rejected session after a fresh login and possible MFA |

Use a private MacBook `.env` (mode 600). Configure separate trusted SSH
aliases with key authentication, known host keys and noninteractive Docker
access. Dev defaults to `GARMIN_DEV_SSH=d`. Set `GARMIN_PROD_SSH` only after
confirming the production host. Override `GARMIN_DEV_CONTAINER` or
`GARMIN_PROD_CONTAINER` if the name differs from `garmin-weight-api`.
Each alias/container pair must refer to a distinct session store.

Start the remote Linux container with a persistent bind mount at `/app/data`
and a server-specific .env without login credentials. The helper runs via
SSH and Docker exec using the installed garminconnect 0.3.2. Fresh login
runs once per target on the MacBook. Only session data travels over SSH
stdin. The helper verifies it before replacing the target file. Renewals
stay on the target and save rotated tokens immediately. The default file
is `data/garmin_tokens/garmin_tokens.json`. A remote TOKEN_STORE_PATH must
stay under /app/data. Keep the mount intact during upgrades. Older images
lack the application-side refresh lock, so avoid concurrent syncs during
manual renewal until the updated app is installed.

The MacBook's Codex schedule runs `make auth-status` daily at 08:00 Halifax
time while the device is available. Manage it in Scheduled on this device.
The schedule is independent of Docker and isn't installed by cloning this
repo. If a check fails, verify SSH connectivity, container state, storage
and Garmin availability before starting a new login. A healthy /health
response alone doesn't verify authentication.

## Docker deployment

### Managed releases

Activate the Mac virtual environment and install requirements.txt and Ruff. Use Node 22.
Run `make format-backend`, then `./scripts/flow test`. Stage intended changes and run
`./scripts/flow release-dev -m "message"` or deploy a published ref with
`./scripts/flow deploy-dev <ref>`. Use `make live-dev` to watch local edits on darman.
Run `make status-dev`, `make logs-dev` or `make rollback-dev` as needed.

Production requires an explicit request. Run `make check-release RELEASE_ENV=prod`,
`make deploy-prod REF=<main-sha>` and `./scripts/flow verify prod <main-sha>`.
Use `make status-prod`, `make logs-prod`, `make backup-prod` and `make rollback-prod`.
The managed service keeps port 8002, /analytics/, /health and the garmin-weight-api container.
The host .env and data stay at ~/garmin-weight-input on darman and
~/dockerStuff/garmin-weight-input on jasonhome. Never sync these directories.
Backups contain private data and tokens. Rollback switches code only. Review schema
compatibility before rollback and restore a matching backup manually if required.

### Standalone Docker setup

Use this only on an unmanaged host.

1. For local Docker, create the local token store as described above. For remote Docker, provision after startup from the MacBook. For a new setup, create
   the virtual environment first with `python3.11 -m venv .venv` or use a newer
   Python. Keep .env and data/ private. Stop other sync workers sharing the
   same database before switching between the local launcher and Docker.
2. For a manual rollout, set `BOULDERING_AUTO_SYNC=false`. Leave the browser
   allowlist empty unless direct cross-origin requests are needed.
3. Use Docker Compose with support for `--wait`. Compose strips surrounding
   quotes in .env. Single-quote values containing literal dollar signs to
   prevent Compose interpolation.
4. On upgrades, stop the writer and take a private backup of the entire data/
   directory before applying migrations. Protect that backup like the token
   store. To roll back, stop the service and restore the matching image and
   data snapshot together.

```bash
docker compose config --quiet
docker compose up --build -d --wait
curl -fsS http://127.0.0.1:8002/health
curl -fsS http://127.0.0.1:8002/api/v1/bouldering/metadata
```

The health check covers the process. The metadata call also verifies API
access and the schema. A fresh database can have zero sessions. Enable
automatic sync when ready, then repeat the Compose up command to recreate
the service with the new settings.

Compose mounts ./data at /app/data. The database defaults to
/app/data/bouldering.sqlite3. For a custom database, set `BOULDERING_DB`
in .env to a container path under /app/data. This keeps SQLite sidecar files, migrations'
version state, Garmin tokens and raw archives together across replacements.
Use container paths for TOKEN_STORE_PATH, or leave it unset for the default.
Compose runs Alembic before Uvicorn. A migration
failure stops startup. Check service logs before retrying. The dashboard requires the local database.

### Browser access

BOULDERING_CORS_ORIGINS accepts a comma-separated list of exact HTTP(S)
origins, for example `https://climb.example.org,http://localhost:4200`.
Include the port when needed. Omit paths, trailing slashes and wildcards.
Invalid configuration prevents startup. The default is same-origin only.
The allowlist applies only to GET and POST under /api/v1/bouldering/.
Compose publishes port 8002 on all host interfaces. Restrict access to
trusted devices at the network level. CORS does not limit direct access.

### Verify persistence without a Garmin login

From the repository root with the virtual environment active, run the
following on a local Docker host with Compose override-tag support.

```bash
docker build -t garmin-weight-input:phase6-check .
.venv/bin/python scripts/check_container.py garmin-weight-input:phase6-check
```

The check uses a temporary Compose project, a private
temporary bind mount, no published ports and no external networking. It checks
startup migration, imports the sanitized 15-attempt fixture, verifies the
summary after restart and forced recreation, then removes the
temporary project. It never mounts your working data directory.
