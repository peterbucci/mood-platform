# Backend Notes

The backend provides the FastAPI application, repositories, database migrations and diary worker.

Follow [Owner access](owner-access.md) to enroll a device, rotate credentials and see which
calls require a bearer key. See [Diary contract](../../apps/backend/diary.md) for observations.

## Database + Migrations

Canonical command from repo root:

```bash
python -m alembic -c apps/backend/alembic.ini upgrade head
```

From `apps/backend`, the equivalent command is:

```bash
alembic -c alembic.ini upgrade head
```

Create a new migration:

```bash
alembic -c alembic.ini revision --autogenerate -m "describe change"
```

The migration environment reads `DATABASE_URL` and converts
`postgresql://...` URLs to `postgresql+psycopg://...` for SQLAlchemy.

## Startup configuration

Use the [local diary example](../getting-started.md#first-time-setup) for a fresh installation.
The API and worker validate the PostgreSQL URL and optional owner UUID before serving or starting
the loop. The API requires a private [owner key](owner-access.md) in every mode. Missing or
invalid values stop the affected process. The worker has no owner login and its health listener
must stay private. A running process still needs working dependencies to pass readiness.

Set `WEARABLE_MODE` consistently on the API and worker, then restart both. A blank or unknown
mode stops startup. Retired Fitbit settings never enable a provider.

| Mode                         | Behavior                                                                                                                                                                                                                            |
| ---------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `diary` (default when unset) | Save check-ins and read history without Google, Fitbit or a new encryption key. Ignore unused provider settings.                                                                                                                    |
| `demo`                       | Use a [separate synthetic database](owner-access.md#isolate-demonstrations) named `mood_demo` or `mood_demo_<suffix>`. Startup rejects this mode on an ordinary database. A demo database always disables Google, even if selected. |
| `google_health`              | Enable [Google Health consent](google-health.md) after local configuration checks pass. Imports require a separate opt-in.                                                                                                          |

For Google Health, set these fields only in the private server environment.

- `GOOGLE_HEALTH_CLIENT_ID` and `GOOGLE_HEALTH_CLIENT_SECRET` are the web OAuth credentials.
  Use nonempty printable ASCII values without spaces. Fitbit credentials cannot substitute.
- `GOOGLE_HEALTH_REDIRECT_URI` must match the [registered callback](google-health.md#prepare-the-server)
  exactly. Use HTTPS with a DNS hostname and the path `/google-health/oauth/callback`.
  Omit user information, trailing slash, query strings and fragments. Same-device development
  can use HTTP on `localhost`, `127.0.0.1` or `[::1]`. Startup checks syntax only.
- `APP_SECRET_ENCRYPTION_KEY` must contain only a URL-safe Fernet key, including the final `=`.
  For new encrypted storage generate one privately
  with `cryptography.fernet.Fernet.generate_key()`. Preserve the original key on upgrades.
- `GOOGLE_HEALTH_SYNC` defaults to `false`. Set it to `true` on the API and worker for
  [scheduled and check-in imports](google-health.md#try-a-live-sync) from a consented account.
- `GOOGLE_HEALTH_TIME_ZONE` defaults to `UTC`. Set the owner's IANA zone before the first
  import so sleep sessions use the intended local dates.

If any Google field fails, the startup log names the fields to fix and Google Health stays
disabled. Diary writes and jobs using stored readings can continue. Correct the server settings
or select `diary`, then restart both processes. Check [wearable status](#wearable-status) again.

### Worker limits

Omit optional overrides for defaults. Blank, nonfinite or out-of-range numbers stop only the
worker. The maximum idle interval must be at least the base interval.

| Setting                          | Default   | Accepted values                               |
| -------------------------------- | --------- | --------------------------------------------- |
| `WORKER_BASE_IDLE_SLEEP_SECONDS` | 1         | 0.1–300 seconds                               |
| `WORKER_MAX_IDLE_SLEEP_SECONDS`  | 5         | 0.1–300 seconds                               |
| `WORKER_BACKOFF_MULTIPLIER`      | 2         | 1–10                                          |
| `WORKER_REQUEST_BATCH_SIZE`      | 100       | Integer 1–1,000                               |
| `WORKER_HEALTH_HOST`             | `0.0.0.0` | Hostname or IPv4 address on a private network |
| `WORKER_HEALTH_PORT`             | 3001      | Integer 1–65,535                              |
| `LOG_LEVEL`                      | `INFO`    | Python logging level name                     |

## Wearable status

After [owner enrollment](owner-access.md#enroll-a-device), `GET /wearables/status` checks the
server's local configuration and stored connection. It never contacts Google or returns credentials.
Normally the response has one field, for example `{"status":"disconnected"}`. An enabled Google
Health setup adds `google_health: true` and `granted`, a list drawn from `steps`, `heart_rate` and
`sleep`. For example, `{"status":"partial","google_health":true,"granted":["steps"]}` means the
owner allowed activity access. It says nothing about whether the watch recorded any steps.

| Status               | Meaning                                                                                                                                         |
| -------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------- |
| `disconnected`       | No consented connection. Valid Google settings alone do not authorize access.                                                                   |
| `invalid_settings`   | Google Health was selected and its configuration is invalid. Fix the fields named in the startup log. This takes precedence over legacy setup.  |
| `migration_required` | The server detected an earlier Fitbit setup. History stays accessible. Google Health requires fresh consent.                                    |
| `demo`               | The API is using a dedicated `mood_demo` or `mood_demo_<suffix>` database. This takes precedence over legacy setup. Owner access still applies. |
| `connected`          | The owner granted all three read permissions. Check sync details for coverage.                                                                  |
| `partial`            | The owner granted a subset. Use **Review permissions** to change the selection.                                                                 |
| `denied`             | Access was declined. The owner can retry when ready.                                                                                            |
| `reconnect_required` | The saved connection is no longer usable. Start fresh consent with **Reconnect Google Health**.                                                 |

For `invalid_settings`, the owner may also receive `setup_issues`. The only possible codes are
`client_id`, `client_secret`, `redirect_uri`, `encryption_key`, `sync` and `time_zone`. The API
omits configured values and diagnostic text. Restart the API and worker after correcting setup.

With imports enabled, `sync` maps `steps`, `heart_rate` and `sleep` to a status and optional
UTC timestamps `last_success_at` and `latest_reading_at`. A signal starts as `pending`.
A successful import reports `ok` for a current reading (including zero) or `absent` if it found
no eligible observations. Both become `stale` with `stale_reason: "sync"` when the last success
is missing or more than an hour old. After a recent successful import with data, a missing
measurement time or one older than an hour (36 hours for sleep) gives `stale_reason: "reading"`.
These display thresholds are independent of the check-in snapshot rules.
`unsupported`, `denied` and `error` describe separate failure modes. Unapproved categories
show `denied` without timestamps. No raw readings appear here.

A failed status lookup returns 503. It does not establish that the owner is disconnected.
The [retired routes](owner-access.md#retired-routes) return 410 after authentication.
Existing rows remain available, including any historical requests marked pending.

## Replay synthetic wearable readings

With the backend Python dependencies installed, run either command from the repository root.
Both print JSON without starting services, reading credentials or writing to the diary.

```bash
python scripts/replay_wearables.py
python scripts/replay_wearables.py --on-time
```

Each run shows 24 hours of raw input at two fixed check-in times on January 15, 2026 in
`America/New_York`. The first command simulates a delayed sync. The second moves only the
arrival of the 09:55 heart-rate sample from 10:02 to 09:56.

| Check-in          | Delayed sync                                                        | On-time sync                                                  |
| ----------------- | ------------------------------------------------------------------- | ------------------------------------------------------------- |
| 10:00 (15:00 UTC) | The 09:55 sample is absent. The morning step count is 12.           | The sample is visible. The step count is still 12.            |
| 14:00 (19:00 UTC) | The sample, the corrected 15 steps and the later spike are visible. | The same readings are visible, with the earlier receipt time. |

Both runs retain the previous night's sleep, a measured zero and a gap with a null value.
The duplicated pulse appears once. These are synthetic inputs for testing, separate from the
[planned feature windows](../../research/evaluation.md#inputs-available-when-answering-begins).

### Read contract

Pass explicit readings to `StaticFitbitPayloadClient(readings=...)`, then call
`WearableReader.read` with a [WearableQuery](../../apps/backend/app/schemas/wearable.py).
An empty fixture stays empty. The legacy `FITBIT_STATIC_PAYLOAD` format has no dated read path.

Replay accepts validated readings or raw mappings. If a measurement fails validation but its
identity, unit, revision and timestamps are valid, replay keeps a null value with
`missing_reason="malformed"`. A measured zero remains zero. Invalid metadata, a sleep session
without an end time and conflicting explicit omissions still fail validation.

- Request one subject and an explicit signal set. Steps use counts, heart rate uses bpm and
  sleep uses minutes asleep. Timestamps require offsets and normalize to UTC. The original
  IANA zone is preserved.
- For each subject, source, signal and record ID, choose the highest revision first available
  by `as_of`, then apply the time window. Repeated copies of a revision keep the earliest
  receipt. Conflicting copies are rejected. A correction never rewrites an earlier read.
- Points fall in `[start, end)`. Complete buckets must fit inside the window. A sleep session
  is included when it ends in `(start, end]`, even if it began the night before. The replay
  sets both `end` and `as_of` to the start of the check-in.

## Snapshot versions

Legacy features retain `extractor_version`, `window_start`, `window_end` and `source_timezone`.
Keep these with the historical data. Each new diary entry has a separate pending
`mood_snapshots` row keyed by entry ID and `FEATURE_EXTRACTOR_VERSION`. The
[diary contract](../../apps/backend/diary.md) explains revisions and replay. A completed job
alone does not establish eligibility for analysis.

## Seed Demo Data

In an [isolated demo environment](owner-access.md#isolate-demonstrations), populate
synthetic request, feature and label history over the last 30 days.

```bash
python apps/backend/scripts/seed_recent_requests_features_labels.py --count 100 --days 30
```

Useful options:

- `--user-id <uuid>` override owner user id
- `--append` keep existing seeded rows and add more
- `--source <text>` custom source tag
- `--fulfilled-ratio 0.75` controls status mix

Notes:

- Set `DEMO_DATABASE_URL` explicitly for the seed process. Only a dedicated demo database is accepted.
- By default, previously seeded rows for the same user and source are replaced.

## Historical records

The seed script populates legacy screens. Save a synthetic check-in in **Diary** to exercise
the four-rating workflow. The following owner-scoped endpoints manage previous snapshots.

- `GET /features/latest`
- `GET /features/{id}`
- `GET /features`
- `DELETE /features/{id}`
  - deletes the feature for the current user
  - deletes every request linked to that feature
  - deletes linked `labels`
  - runs as one transaction, so no partial cleanup is committed

These owner-scoped endpoints manage historical requests.

- `GET /requests`
- `GET /requests/{id}`
- `GET /requests/pending/count`
- `DELETE /requests/{id}`
  - deletes the request for the current user
  - if the request is linked to a feature snapshot, deletes that snapshot too
  - deletes linked `labels`
  - if legacy data has multiple requests linked to the same snapshot, deleting either side deletes the full connected unit
  - ownership is enforced; unknown or other-user request returns `404`
  - runs as one transaction, so cleanup is fully committed or fully rolled back

## Diary worker

Check-ins save even when the worker is stopped. By default snapshot jobs wait. To exercise
stored readings in an isolated environment, upgrade through Alembic `20261217_000027`, set
`FEATURE_EXTRACTOR_VERSION=diary-window-v3` for both the API and worker, then restart both.
Only entries queued for that version are processed. The default setting leaves jobs pending.
Neither Fitbit credentials nor `FITBIT_STATIC_PAYLOAD` enable sync.

| Extractor         | Output                                               | Model input                                    |
| ----------------- | ---------------------------------------------------- | ---------------------------------------------- |
| `diary-window-v1` | Step and heart rate windows                          | Historical replay only                         |
| `diary-window-v2` | Adds main sleep and bedtime summaries                | Historical replay only                         |
| `diary-window-v3` | Validated summaries, provenance and typed predictors | Requires a separate study eligibility decision |

To roll back, restore the previous setting on both services. The worker leaves other
versions and completed jobs untouched. Old results need a fresh extraction from eligible
stored readings at the original cutoff. Changing a version string cannot upgrade a snapshot.

The migration creates an empty `wearable_readings` table. Downgrade stops if the table contains
data. The [repository](../../apps/backend/app/repositories/wearable_repository.py) records each
owner's source revisions independently of diary saves. The writer supplies the time this system
first learned of a revision. Retrying an insert cannot move that time, even backwards.
The snapshot extractor reads this table without contacting a provider or importing fixtures.
The optional Google Health task writes revisions independently of extraction.
With no eligible readings it records a missing result. A later sync cannot fill in that snapshot.

### Late wearable readings

Each new non-retrospective v3 entry also queues a `diary-completed-v1` record in
`mood_completions`. The deadline is 24 elapsed hours after observation start, even across
daylight saving changes. At or after the deadline the worker finalizes the record using
the last revision first received by that deadline.
The measurement window and freshness clock stay at the original start. An offline upload or
worker restart after the deadline can finish immediately using the same historical cutoffs.
The original `mood_snapshots` row remains the sole source for prospective predictions.

The extractor uses stored measurements only. It waits for in-flight imports, locks the pending
job, verifies current permissions against the grant pinned on submission and commits once.
A new grant cannot expand an older job. Missing or withdrawn permission leaves the affected
signal missing. A local replay cannot use Google readings. Deleting the diary entry cascades
to both views. See the [diary API](../../apps/backend/diary.md) for the paired read and export.

With Google Health sync enabled at save and on the worker, an entry saved before its
deadline can also request an [early import](google-health.md#try-a-live-sync). The worker
checks stored revisions available at each pass under the same grant and updates a
[display preview](../../apps/backend/diary.md#watch-readings-in-the-app). The first pass
keeps requests only for missing, stale or incomplete signals that another sync could fill.
Deletion, loss of permission or the deadline stops outstanding requests. The preview never
replaces either saved view or supplies export data.

Upgrade the database before starting the new API and worker. Neither migration backfills
old entries. To preserve existing state, roll back the application with the schema intact.

- `20261217_000027` refuses to drop a request list (even empty), a stored or pending
  preview or a provider retry deadline.
- `20261217_000026` requires an empty `mood_completions` table for downgrade.

### Measurement windows

The worker uses the original `observed_at`, even after an offline upload. It selects the highest
revision available **at or before** that instant, then checks the measurement window. For a
10:00:37 start, the last 30 completed UTC minutes run from 09:30:00 through 10:00:00.

- Points must fall in `[09:30, 10:00)`. One-minute buckets must start on a minute boundary
  at or after 09:30 and finish by 10:00. A 09:59 bucket received at 10:00:15 counts.
  A 10:00:10 point is in an unfinished minute. UTC arithmetic preserves the preceding
  minutes across local midnight and clock changes.
- Group readings by source and minute. A complete bucket takes priority over points in that
  minute. Repeated samples count once. Conflicting copies invalidate that minute. Sum step
  increments and average heart-rate points within a minute. Give each observed minute equal
  weight. A measured zero counts toward coverage. A gap contributes no value.
- Prefer a source meeting both thresholds below, then the most observed minutes, the newest
  reading and the alphabetically first source ID. Never add overlapping devices together.
- `signals` retains the step total and mean bpm, including partial results, alongside each
  source, unit, number of observed minutes, coverage fraction, latest measurement, latest
  availability and any omission reason. A missing value stays null.
- Following the [draft evaluation plan](../../research/evaluation.md#inputs-available-when-answering-begins),
  each minute-based signal needs at least 24 observed minutes and a latest point or bucket end
  within five minutes of observation start to supply `steps_per_observed_minute` or
  `mean_heart_rate_bpm`. Retrospective entries keep their summaries with no predictors.
  A usable window alone does not establish study eligibility.

Historical replay uses the same minute boundaries. Time-only samples refer to the supplied
local date, defaulting to the anchor's date. Supply explicit offsets for repeated wall times.
Undated legacy receipts, daily totals and composite scores are outside this extractor.

### Previous-night sleep

Starting with `diary-window-v2`, use the exact observation start, including seconds. After resolving
revisions available by that instant, select the main sleep with the latest end in
`(cutoff − 24 hours, cutoff]`. Break ties by ascending source ID, then record ID. Require both
endpoints and positive minutes asleep within the elapsed UTC duration. Ignore naps, gaps,
unfinished sessions and late arrivals. With no qualifying session, `signals.sleep.value`
stays null and `predictors` omits `sleep_minutes`. Only the reported minutes asleep enter
the predictor vector.

For the descriptive bedtime spread, use the same tie rule to keep one main session per
local wake date. Take seven calendar dates ending on the selected wake date. If there is
no current session, end on the cutoff date in the latest available session's zone. Skip
missing dates without extending the window or filling in values. Convert each bedtime
using the original time zone at sleep onset and count whole minutes since local noon.
The population standard deviation of 23:50 and 00:10 is 10 minutes.

`signals.sleep.bedtime` reports the valid-night count, minimum and window size. With fewer
than two valid nights, the spread is null with reason `insufficient_nights`. This summary
is separate from the proposed prior-day personal baseline. Historical Fitbit replay uses
the same selection for dated sessions and reports `sleepValidNights7d` and
`bedtimeStdDev7d` (hours). When a historical receipt time is unknown, replay uses session
end for descriptive summaries only. The diary worker reads only records with known receipt times.

### Predictor contract

The [v3 schema](../../apps/backend/app/schemas/predictors.py) accepts three numeric fields
in `predictors`. They are `steps_per_observed_minute`, `mean_heart_rate_bpm` and
`sleep_minutes`. A measured zero stays zero. The worker omits unsupported values, preserves
reasons in `signals` and records the source, units, latest measurement, availability and
coverage. Sleep coverage is one for an eligible session and zero otherwise. Time and source
stay null when unknown.

Use [`predictors_for_entry(repo, entry_id)`](../../apps/backend/app/services/features/snapshot.py)
with an owner-scoped diary repository. It checks the stored version, cutoff, signal support,
availability and vector against the observation. Unknown fields at any depth cause rejection.
The returned `SensorPredictors` contains no IDs, answers, notes, context or job metadata.
Serialize with `model_dump(exclude_none=True)` to omit missing dimensions. The archived
Fitbit path keeps categorical labels separate from newly built display features.

`fulfilled_at` records job completion. An empty vector or recalled entry has
`analysis_eligible=false`. With usable signals the value is null until independent protocol
checks. The [prior-answer baseline](../../apps/backend/diary.md#prior-answers-for-history)
has its own inputs and never enters the stored wearable snapshot.

### Test with synthetic data

From the repository root, install the [test dependencies](../../AGENTS.md#verify-from-the-repository-root).
Set `DATABASE_URL` in the current shell to a disposable PostgreSQL 16 instance with a role
that can create temporary databases. Use a dedicated test environment with no personal records
or wearable credentials.

```sh
python -m pytest apps/backend/tests/test_owner_access.py apps/backend/tests/test_diary_api.py -q
python -m pytest apps/backend/tests/test_wearables.py apps/backend/tests/test_worker_retirement.py -q
python -m pytest apps/backend/tests/test_sensor_windows.py apps/backend/tests/test_legacy_intraday_cutoff.py -q
python -m pytest apps/backend/tests/test_sensor_replay_windows.py -q
python -m pytest apps/backend/tests/test_main_sleep.py apps/backend/tests/test_fitbit_feature_builder.py -q
python -m pytest apps/backend/tests/test_predictor_snapshot.py apps/backend/tests/test_predictor_history.py -q
python -m pytest apps/backend/tests/test_stored_window_worker.py apps/backend/tests/test_wearable_repository.py -q
```

The sensor replay tests compare the worker's saved snapshots with in-memory results across
the New York spring clock change. They check gaps, measured zeros, stale readings and partial
sleep history. A late correction only affects check-ins made after it arrived. Inspect each
signal's `missing_reason`, coverage and timestamps to see why a predictor was excluded.

The diary tests save and replay synthetic observations and inject an extractor that receives
only the owner and observation cutoff. They verify that a late result cannot restore a deleted
entry. The wearable and worker tests cover local status, retired routes and disabled provider
calls. Check that the database tests ran, since they skip when `DATABASE_URL` is missing.

### Start and inspect the worker

After [local setup](../getting-started.md#local-development-stack), start the worker from the
repository root and check its container health.

```sh
docker compose up -d --build worker
docker compose ps worker
```

For a host process, run `python -m app.worker` from `apps/backend`. Keep the worker health
listener private. `GET /healthz` on the worker's internal port (default 3001) reports process
and loop state. Compose does not publish that port. An idle worker can be healthy.

See [worker limits](#worker-limits) for listener, polling and batch settings.
