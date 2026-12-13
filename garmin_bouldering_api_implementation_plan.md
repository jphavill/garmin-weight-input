# Garmin Bouldering Statistics API — Implementation Plan

**Repository:** https://github.com/jphavill/garmin-weight-input  
**Scope:** Backend/API only, designed to support a separate charting frontend.  
**Status:** Recent fēnix 7X data inspected. Older history still needs validation.

## Confirmed recording and reporting rules

- One fēnix 7X throughout. V grades only. Every attempt is logged separately, including failures and repeated sends. No post-session edits.
- **Total attempts** is the only volume metric. Three failures followed by a send count as four attempts and one **completed climb**. Never deduplicate by grade.
- **Send rate** is completed / (completed + failed), overall and independently per grade. The example above gives 25% for that grade. Compute rates before outcome filtering. Omit rates with no denominator.
- **Grade progression** compares the distribution of completed V grades over time. Use the maximum for peak difficulty, median for typical difficulty and nearest-rank P75/P90 for the upper end. Include repeats and report sample size. Average only completed grades.
- Session duration includes rests. Active climbing time sums climb intervals only. Group by session start in America/Halifax with Monday weeks.
- MVP covers today and the preceding 29 Halifax dates. Later backfill up to four years in small resumable windows with checkpoints and pauses on throttling.
- Keep Garmin local-only under homelab-platform. Use project-specific scripts alongside init_auth.py, shared Make targets unchanged. Follow fullstack-app-template conventions for future shared work.

## 1. Goal and architecture

Extend the existing `garmin-weight-input` FastAPI service into a read-only bouldering analytics API. Use Garmin Connect as the source of truth, synchronize historical bouldering sessions into a local database, normalize individual climbs and grades, and expose chart-ready statistics.

Target analytics include:

- Completed boulders by V grade over time.
- Climbing volume by week, month, and year.
- Total attempts, completed climbs and send rates.
- Grade progression (maximum, average, median, 75th and 90th percentile).
- Session frequency, duration, and calendar heatmaps.
- Comparisons between periods and counts above a chosen grade threshold.

### Data flow

```text
Garmin Connect
    |
    v
Existing Garmin SSO client
    |
    v
Activity list + per-activity typed splits/details
    |
    v
Parser and grade/outcome normalization
    |
    v
SQLite (sessions, climbs, sync state)
    |
    v
FastAPI analytics endpoints
    |
    v
Separate Angular or other charting frontend
```

## 2. Existing repository components to reuse

| Existing component | Intended reuse |
|---|---|
| `app.py` | Existing FastAPI application and router registration. |
| `api/routes.py` | Keep existing functionality; register a separate bouldering router. |
| `auth/garmin_auth.py` | Reuse Garmin SSO token authentication. |
| `services/shoe_wear_service.py` | Refer to existing date-range activity retrieval pattern. |
| `models/` | Add typed Pydantic and database models. |
| `tests/` | Extend pytest suite. |
| Docker Compose | Preserve deployment pattern; add persistent database volume. |

The repository uses `garminconnect==0.3.2`. The library includes `get_activity_typed_splits(activity_id)`, a promising source of individual bouldering records. Other relevant methods include `get_activities_by_date(...)`, `get_activity(activity_id)`, `get_activity_splits(activity_id)`, `get_activity_split_summaries(activity_id)`, and `get_activity_details(activity_id)`.

Use the observed field mapping in Phase 1. The API should not infer grade or successful ascent information from session summaries.

## 3. API conventions

**Base path:** `/api/v1/bouldering`

Common query parameters, where applicable:

| Parameter | Example | Semantics |
|---|---|---|
| `start_date` | `2026-01-01` | Inclusive start date. |
| `end_date` | `2026-12-31` | Inclusive end date. |
| `granularity` | `month` | `day`, `week`, `month`, `year`. |
| `grades` | `V3,V4,V5` | Optional grade filter. |
| `outcome` | `completed` | `completed`, `failed`, `all`. Only completed and failed are stored outcomes. |
| `timezone` | `America/Halifax` | Configurable default. |

Use timezone-aware timestamps, Monday-start ISO weeks, and calendar-year grouping. Return empty time buckets as zeros rather than skipping dates. Expose camelCase response properties. Keep grade indices numeric and return human-readable grade labels too.

### Endpoint inventory

| Method | Path | Purpose | Priority |
|---|---|---|---|
| GET | `/sessions` | Paginated climbing sessions. | P0 |
| GET | `/sessions/{activity_id}` | Detailed session and climbs. | P0 |
| GET | `/summary` | Aggregate KPI cards. | P0 |
| GET | `/trends` | Day/week/month/year time buckets with grade counts and metrics. | P0 |
| GET | `/grade-distribution` | Aggregate grade counts and send rates. | P0 |
| GET | `/grade-progression` | Hardest, mean, median, P75, P90, grade-threshold counts. | P0 |
| GET | `/calendar` | Daily values for calendar heatmaps. | P1 |
| GET | `/review`, `/review/{issue_id}` | Rejected records and raw evidence. | P0 |
| GET | `/metadata` | Supported metrics, scales, date coverage, and capabilities. | P1 |
| GET | `/sync/status` | Last sync, sync job state, errors. | P0 |
| POST | `/sync` | Trigger initial, incremental, or forced sync. | P0 |

## 4. Detailed endpoint contracts

All JSON examples below are **illustrative**, not actual Garmin data.

### 4.1 GET `/sessions`

```http
GET /api/v1/bouldering/sessions?start_date=2026-01-01&end_date=2026-12-31&limit=50&offset=0
```

```json
{
  "total": 2,
  "items": [
    {
      "activityId": 123456,
      "startTime": "2026-10-15T18:30:00-03:00",
      "durationSeconds": 5400,
      "totalAttempts": 24,
      "completedClimbs": 16,
      "failedClimbs": 8,
      "highestCompletedGrade": "V5",
      "averageCompletedGrade": 3.4
    },
    {
      "activityId": 123457,
      "startTime": "2026-10-12T19:00:00-03:00",
      "durationSeconds": 4200,
      "totalAttempts": 18,
      "completedClimbs": 12,
      "failedClimbs": 6,
      "highestCompletedGrade": "V4",
      "averageCompletedGrade": 2.8
    }
  ]
}
```

Support pagination and later optional sort by date, highest completed grade, or duration. Values should reflect actual normalized source records; absent source fields must not be fabricated.

### 4.2 GET `/sessions/{activity_id}`

Return session metadata, summary, and normalized climb records. Optionally support `include_climbs=false`.

```json
{
  "activityId": 123456,
  "date": "2026-10-15",
  "durationSeconds": 5400,
  "summary": {
    "completedClimbs": 3,
    "failedClimbs": 1
  },
  "climbs": [
    {
      "sequence": 1,
      "grade": "V3",
      "gradeIndex": 3,
      "outcome": "completed",
      "durationSeconds": 75
    },
    {
      "sequence": 2,
      "grade": "V4",
      "gradeIndex": 4,
      "outcome": "completed",
      "durationSeconds": 110
    },
    {
      "sequence": 3,
      "grade": "V5",
      "gradeIndex": 5,
      "outcome": "failed",
      "durationSeconds": 95
    }
  ]
}
```

Sample climb array is abbreviated. Validate whether Garmin supplies climb duration and attempt outcome at this level.

### 4.3 GET `/summary`

```http
GET /api/v1/bouldering/summary?start_date=2026-01-01&end_date=2026-12-31
```

```json
{
  "totalSessions": 64,
  "totalAttempts": 1280,
  "completedClimbs": 910,
  "failedClimbs": 370,
  "sendRate": 0.7109,
  "totalDurationSeconds": 345600,
  "averageAttemptsPerSession": 20,
  "highestCompletedGrade": "V6",
  "averageCompletedGrade": 3.2
}
```

Provide common dashboard KPIs; compute aggregations server-side for consistent frontend definitions. Link to the separate review queue for rejected records.

### 4.4 GET `/trends`

Primary charting endpoint. One row per time bucket, with overall metrics and by-grade breakdown.

```http
GET /api/v1/bouldering/trends?start_date=2026-01-01&end_date=2026-12-31&granularity=month
```

```json
{
  "granularity": "month",
  "buckets": [
    {
      "period": "2026-01",
      "startDate": "2026-01-01",
      "sessionCount": 8,
      "totalAttempts": 155,
      "completedClimbs": 120,
      "failedClimbs": 35,
      "durationSeconds": 43200,
      "sendRate": 0.7742,
      "completedByGrade": {
        "V0": 2,
        "V1": 8,
        "V2": 20,
        "V3": 45,
        "V4": 35,
        "V5": 10
      }
    },
    {
      "period": "2026-02",
      "startDate": "2026-02-01",
      "sessionCount": 9,
      "totalAttempts": 190,
      "completedClimbs": 148,
      "failedClimbs": 42,
      "durationSeconds": 48600,
      "sendRate": 0.7789,
      "completedByGrade": {
        "V0": 3,
        "V1": 6,
        "V2": 15,
        "V3": 50,
        "V4": 52,
        "V5": 22
      }
    }
  ]
}
```

**Planned behavior** Return failed counts by grade as well as completed counts, provided Garmin exposes meaningful attempt outcomes. Can power total volume, stacked grade volume, session count, duration, send rate, and grade-threshold volume charts.

### 4.5 GET `/grade-distribution`

```http
GET /api/v1/bouldering/grade-distribution?start_date=2026-01-01&end_date=2026-12-31
```

```json
{
  "grades": [
    {"grade": "V3", "gradeIndex": 3, "completed": 150, "failed": 30, "totalAttempts": 180, "sendRate": 0.8333},
    {"grade": "V4", "gradeIndex": 4, "completed": 120, "failed": 70, "totalAttempts": 190, "sendRate": 0.6316},
    {"grade": "V5", "gradeIndex": 5, "completed": 45, "failed": 75, "totalAttempts": 120, "sendRate": 0.375}
  ]
}
```

Support grade histogram and send-rate-by-grade charts. Define denominator explicitly and exclude rejected records.

### 4.6 GET `/grade-progression`

```http
GET /api/v1/bouldering/grade-progression?granularity=month&start_date=2026-01-01&end_date=2026-12-31
```

Return per-period maximum completed grade, average grade index, median, 75th percentile, 90th percentile, and the number of completions at/above configurable grade thresholds (e.g. `min_grade=V5`). An isolated maximum grade can be an outlier; P75/P90 provides a useful longer-term progression view. For empty buckets, omit undefined statistics and retain zero counts.

### 4.7 GET `/calendar`

```http
GET /api/v1/bouldering/calendar?year=2026&metric=completed_climbs
```

```json
{
  "year": 2026,
  "metric": "completed_climbs",
  "days": [
    {"date": "2026-01-01", "value": 0},
    {"date": "2026-01-02", "value": 24},
    {"date": "2026-01-03", "value": 0}
  ]
}
```

Include every day in the year. Supported metrics should include `session_count`, `completed_climbs`, `total_attempts` when available, and `duration_seconds`.

### 4.8 GET `/metadata`

Expose available history date range, supported grade scales and filters, known metrics, sync freshness, and whether grade-level or attempt-level fields are actually available in the source. This keeps a frontend from assuming every historical record has the same level of detail.

### 4.9 GET `/sync/status` and POST `/sync`

Support initial historical backfill, incremental refresh, and force-refresh of older activity data. For long-running jobs, return HTTP `202 Accepted` and a job ID, and expose progress/errors through `/sync/status`.

## 5. Charts to support (without implementing frontend)

| Chart | Endpoint | Preferred visualization |
|---|---|---|
| Completed climbs by V grade over time | `/trends` | Stacked weekly/monthly bar chart |
| Total attempts per period | `/trends` | Bar chart |
| Session count per week/month/year | `/trends` | Bar chart |
| Failures vs completions | `/trends` | Stacked bar |
| Grade histogram | `/grade-distribution` | Horizontal bar |
| Completion rate by grade | `/grade-distribution` | Bar |
| Highest completed grade over time | `/grade-progression` | Line |
| P75/P90 completed grade over time | `/grade-progression` | Multi-series line |
| Climbing activity consistency | `/calendar` | Calendar heatmap |
| Total session duration per period | `/trends` | Area or bar |
| Completions above V4/V5/V6 threshold | `/grade-progression` or `/trends` | Line or bar |

**First three to design around:** stacked grade-volume bars, total climbing volume over time, and upper-percentile grade progression.

### Separate review section

Expose authenticated GET `/review` and `/review/{issue_id}` under the same namespace. List activity ID, split index where available, source, JSON field path, offending value and parsing reason. Detail provides the private raw Garmin data. Restrict lookup to stored issue IDs. Keep raw payloads out of logs and regular responses.

Store issues separately from valid climbs, linked to a versioned raw archive. Exclude malformed climbs from every chart and normal response. Preserve valid sibling attempts when independently verifiable. Suppress incomplete session summaries and derived durations. If session boundaries or split structure cannot be trusted, quarantine the entire session. Never emit placeholder rows or null metrics. Resolve issues after successful reprocessing.

## 6. Persistence and data modeling

Start with **SQLite + SQLAlchemy + Alembic**. Historical personal training records are small enough that a separate analytical database, Redis, or precomputed aggregates are unnecessary in V1.

### `bouldering_sessions`

- `activity_id` (primary key; Garmin activity ID)
- `started_at` (timezone-aware timestamp)
- `duration_seconds`
- `activity_name`
- `garmin_updated_at` (when available)
- `last_synced_at`
- `sync_status`
- Required private raw archive reference

### `bouldering_climbs`

- `id` (primary key)
- `activity_id` (foreign key)
- `split_index` (ordered index, unique within activity)
- `grade_raw`
- `grade_system`
- `grade_index` (required numeric V scale)
- `outcome` (`completed`, `failed`)
- `duration_seconds` (nullable)
- `started_at` (nullable)
- Unique constraint: `(activity_id, split_index)`

### `garmin_sync_state`

- `id`
- `last_successful_sync`
- `last_attempted_sync`
- `status`
- `activities_processed`
- `error_message`

### Semantic requirements

1. Distinguish successful climb records, unsuccessful attempts, and distinct problems/routes. Do not report unique-route counts unless reliable identifiers exist.
2. Preserve original grade and grade scale before conversion; use an explicit grade mapping.
3. Quarantine missing or invalid grades and outcomes. Never substitute V0 or failed.
4. Distinguish elapsed session duration from actively climbing duration.
5. Retain raw Garmin JSON for all imports, so format changes are debuggable.
6. Keep ingestion separate from analytics: chart requests query normalized local data only.

## 7. Garmin synchronization

### Historical backfill

1. Default to the trailing 30 days. Require explicit windows for later historical batches.
2. Fetch all activities within date windows using `get_activities_by_date()`.
3. Filter for the confirmed Garmin bouldering activity type.
4. For each activity, fetch `get_activity_typed_splits()` plus optional metadata/details.
5. Parse climbs, ignore rest splits, normalize grade/outcome.
6. Upsert sessions and replace their associated climbs transactionally.
7. Log successful, skipped, rejected, and failed activities.

Use batching, bounded concurrency, and retry/backoff for transient Garmin API failures. Store progress for resumable large backfills.

### Incremental refresh

- Support on-demand sync; optionally schedule every 6–12 hours.
- Recheck approximately the previous 7 days to capture late uploads or edits.
- Allow explicit full/force refresh for older changes.
- Reconcile Garmin-deleted records during deliberate full refreshes.
- Maintain usable analytics from existing local data during Garmin outages.

### Caching

| Data | Source | Update policy |
|---|---|---|
| Historical activities | SQLite | Backfill plus periodic reconciliation |
| Recent activities | SQLite | Incremental Garmin sync |
| Trend aggregates | SQLite queries | Calculate per API request initially |
| Frontend charts | API responses | No dedicated cache initially |

## 8. Proposed repository structure

```text
garmin-weight-input/
├── app.py
├── api/
│   ├── routes.py
│   └── bouldering_routes.py
├── auth/
│   └── garmin_auth.py
├── core/
│   ├── errors.py
│   ├── config.py
│   └── database.py
├── models/
│   ├── requests.py
│   ├── bouldering_db.py
│   └── bouldering_schemas.py
├── services/
│   ├── shoe_wear_service.py
│   └── bouldering/
│       ├── garmin_client.py
│       ├── parser.py
│       ├── grades.py
│       ├── sync_service.py
│       ├── repository.py
│       └── analytics_service.py
├── migrations/
├── tests/
│   ├── fixtures/bouldering/
│   ├── test_bouldering_parser.py
│   ├── test_bouldering_sync.py
│   ├── test_bouldering_analytics.py
│   └── test_bouldering_api.py
├── requirements.txt
└── docker-compose.yml
```

## 9. Implementation phases and tasks

### Phase 1 — Validate Garmin data

#### Observed Garmin fields

- Filter listings on `activityType.typeKey = bouldering`. Read `summaryDTO.elapsedDuration` from activity details for elapsed session seconds.
- In typed `splits`, keep `messageIndex` as the original split index, including gaps after excluding `CLIMB_REST`. Each `CLIMB_ACTIVE` represents one attempt. No reliable problem identifier appeared.
- Map `CLIMB_COMPLETED` to completed and `CLIMB_ATTEMPTED` to failed. Compare against the active split summary's `numClimbsCompleted`, `numClimbsAttempted` and `noOfSplits`. The second field counts failures only.
- Read `gradeValue.valueKey` on scale `VERMIN`. Preserve VB as raw and count it as V0 in every calculation per user preference. Use the numeric suffix for V grades. Garmin sortOrder is offset (V4 has sortOrder 5).
- Sum active `duration` in seconds, including fractional seconds. Garmin reports zero movingDuration even for active climbs. Use `startTimeGMT` as UTC for grouping after Halifax conversion.
- Sanitized samples under `tests/fixtures/bouldering/` preserve the split order and matching summary. Identity, timestamps and physiological fields are removed. Keep full responses under ignored data/bouldering/.


- [x] Write a diagnostic script using existing Garmin authentication (collect_bouldering.py).
- [x] Fetch one real recent bouldering activity and inspect `get_activity()`, `get_activity_typed_splits()`, `get_activity_split_summaries()`.
- [x] Save anonymized sample JSON as test fixtures.
- [x] Confirm bouldering activity type key, grade fields and scale, send/fail status, rest split representation, optional duration, and climb ordering.
- [ ] Check older activities for compatible data.
- [x] Document missing fields and limitations; adjust API semantics before coding aggregations.

**Deliverable:** Grounded Garmin input schema and fixture library.

### Phase 2 — Database and parser

- [x] Add SQLite, SQLAlchemy, Alembic and migrations.
- [x] Implement session, climb, and sync-state tables.
- [x] Create Garmin adapter using existing auth/client.
- [x] Parse typed splits into normalized internal records.
- [x] Implement grade conversion with preserved raw scale.
- [x] Test missing grades, rest segments, unknown outcomes, and conversions.

**Deliverable:** Raw Garmin activity can be reliably persisted as normalized records.

### Phase 3 — Sync lifecycle

- [x] Implement historical backfill with batched requests.
- [x] Implement idempotent upsert and incremental refresh.
- [x] Handle Garmin failures, retries, and partial activity failures.
- [x] Add `POST /sync` and `GET /sync/status`.
- [x] Test updated activities, repeated syncs, and transactional rollback.

**Deliverable:** Local climbing history stays synchronized.

### Phase 4 — Core read API

- [x] Implement `GET /sessions` and `GET /sessions/{activity_id}`.
- [x] Implement `GET /summary`.
- [x] Implement `GET /trends` for day/week/month/year.
- [x] Implement `GET /grade-distribution` and the separate review endpoints.
- [x] Implement `GET /grade-progression` with max, average, median, P75/P90, thresholds.
- [x] Validate date boundaries, empty time buckets, filters, and sums.
- [x] Add response examples to generated OpenAPI docs.

**Deliverable:** Ready for first frontend dashboards.

### Phase 5 — Advanced analytics

- [x] Implement `GET /calendar` with zero-filled days.
- [x] Add `GET /metadata` for source capabilities, scales, and date coverage.
- [x] Test sparse history and periods without graded climbs.

**Deliverable:** Longer-term difficulty and consistency analytics.

### Phase 6 — Production integration

- [x] Register new router without breaking existing endpoints.
- [x] Add persistent SQLite volume to Docker configuration.
- [x] Require authentication on new bouldering endpoints including review and sync. Preserve existing integrations.
- [x] Configure narrowly scoped CORS for frontend origin(s).
- [x] Verify container restarts preserve data.
- [x] Document configuration and example API requests.

**Deliverable:** Deployable, documented backend API.

## 10. Testing requirements

| Scenario | Required result |
|---|---|
| Activity synchronized twice | No duplicate session/climb rows |
| Garmin grade edited | Local row updated on resync |
| Rest splits present | Excluded from climb counts |
| Grade absent | Review only, never interpreted as V0 |
| No climbs during a week | Zero-valued weekly bucket |
| Session crosses midnight | Consistent grouping by session start date |
| Activity from another timezone | Normalized date grouping |
| Garmin temporarily unavailable | Local read endpoints remain operational |
| Sync fails halfway through | Already-valid stored data remains intact |
| Activity has no detailed splits | Archive and flag session for review only |
| Mixed V / Fontainebleau grades | Flag unexpected non-V grades for review |
| No valid completed grades in bucket | Omit undefined grade statistics |

Use fixture-driven tests for Garmin parsing. Mock Garmin in all API, sync, and analytical tests so CI does not require live account credentials.

## 11. Recommended defaults

| Decision | Default |
|---|---|
| Database | SQLite + SQLAlchemy + Alembic |
| Source | Garmin Connect |
| Garmin library | Keep existing `garminconnect==0.3.2` initially |
| Framework | Existing FastAPI |
| Namespace | `/api/v1/bouldering` |
| Response keys | camelCase |
| Default grade scale | V grade with raw scale retained |
| Week start | Monday |
| Timezone | `America/Halifax` |
| Historical import | Trailing 30 days, then staged backfill up to four years |
| Sync | On demand; optional periodic refresh |
| API access | API key protected |
| Trend calculations | Database aggregations on request |
| Frontend | Out of scope |

## 12. Future enhancements (not V1)

- Rolling 4-week volume and moving averages.
- Time/attempt counts at or above specific project grades.
- Year-over-year grade comparisons.
- Indoor versus outdoor session filtering if supported by activity metadata.
- Unique problem/project success, but only if Garmin provides usable IDs.
- Precomputed aggregates if dataset or usage eventually warrants optimization.

## Final implementation recommendation

Prioritize historical import, robust parsing and normalization, persistent sessions/climbs, and the core read endpoints including grade progression and review. These provide nearly all the data needed for the first dashboard. Add the calendar afterward.

**Implementation status** — Phases 1–6 implemented for the 30-day MVP. Container persistence verified locally with sanitized fixtures. Older activity formats still need validation before a historical rollout. See README.md for configuration and deployment.
