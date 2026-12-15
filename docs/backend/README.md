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

## Wearable status

After [owner enrollment](owner-access.md#enroll-a-device), `GET /wearables/status` returns a
single field such as `{"status":"disconnected"}`. The server reads the database name and checks
for legacy settings or tokens locally. No credential values are returned and no provider is called.

| Status               | Meaning                                                                                                                                         |
| -------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------- |
| `disconnected`       | There is no wearable setup. The diary works independently.                                                                                      |
| `migration_required` | The server detected previous Fitbit setup in storage or the environment. History stays accessible. Google Health will require fresh consent.    |
| `demo`               | The API is using a dedicated `mood_demo` or `mood_demo_<suffix>` database. This takes precedence over legacy setup. Owner access still applies. |
| `connected`          | Reserved for a future consented connection. This release performs no live sync.                                                                 |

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

The worker runs independently of the API. It starts with `DATABASE_URL` and no live extractor.
It ignores historical requests, Fitbit credentials and `FITBIT_STATIC_PAYLOAD`. New check-ins
appear in the diary immediately. Their snapshot jobs wait for an extractor without delaying
reads, edits or deletion. A permanent provider configuration error pauses extraction until
the configuration is corrected and the worker is restarted.

### Test with synthetic data

From the repository root, install the [test dependencies](../../AGENTS.md#verify-from-the-repository-root).
Set `DATABASE_URL` in the current shell to a disposable PostgreSQL 16 instance with a role
that can create temporary databases. Use a dedicated test environment with no personal records
or wearable credentials.

```sh
python -m pytest apps/backend/tests/test_owner_access.py apps/backend/tests/test_diary_api.py -q
python -m pytest apps/backend/tests/test_wearables.py apps/backend/tests/test_worker_retirement.py -q
```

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

Use `WORKER_HEALTH_HOST` and `WORKER_HEALTH_PORT` for the listener. The idle loop honors
`WORKER_BASE_IDLE_SLEEP_SECONDS`, `WORKER_MAX_IDLE_SLEEP_SECONDS` and
`WORKER_BACKOFF_MULTIPLIER`. `WORKER_REQUEST_BATCH_SIZE` limits the batch when an extractor
is supplied.
