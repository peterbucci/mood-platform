# Mood Platform architecture

The current app connects a mobile client to a FastAPI API, a worker and PostgreSQL. V2 keeps those
deployment units. The design below separates saving a diary entry, collecting sensor data, constructing
a historical snapshot and evaluating models. Each can succeed or fail independently.

See [AGENTS.md](../AGENTS.md) for conventions and checks. The [mobile notes](frontend/README.md)
and [backend notes](backend/README.md) describe the existing product. The
[diary](../apps/backend/diary.md) and [owner access](backend/owner-access.md) are implemented.
Google Health imports are opt-in. Prospective evaluation remains planned.

## Ownership and dependencies

| Boundary                  | Owns                                                                           | Hands off                                                   |
| ------------------------- | ------------------------------------------------------------------------------ | ----------------------------------------------------------- |
| Expo client               | Explicit ratings, local draft, prompt identity, device time and zone, retry UI | A versioned submission with a stable client event ID        |
| FastAPI and diary service | Owner authorization, wearable consent, validation, revision and deletion rules | A durable diary entry and an optional enrichment request    |
| PostgreSQL repositories   | Transactions, uniqueness, owner isolation, event and revision links            | Bounded history queries and point-in-time reads             |
| Ingestion job             | Permission checks, pagination, units, source IDs, revisions, sync checkpoints  | Normalized readings with observation and availability times |
| Snapshot job              | Cutoff, allowed inputs, coverage, missing reasons and extractor version        | An auditable predictor snapshot for an observation          |
| Offline research          | Eligibility, local-day splits, model fitting, scoring and reproducibility      | Aggregate results and synthetic examples                    |

The API and jobs share domain services and repositories. Put ingestion scheduling in the worker, provider
protocols in adapters, and deterministic window calculations in feature functions. Keep SQL in
repositories. Use the existing app and worker processes until a measured scaling need justifies
another service.

## Three data paths

### 1. Record a check-in

The mobile client generates an event ID once. On the first deliberate interaction, capture observation
time and the original IANA zone. Retain the prompt ID and instrument version through offline retries.
The API resolves the authenticated owner, validates the submission and commits the entry before
acknowledging it. Persist any pending enrichment intent durably so retries cannot create duplicate
jobs. No network fetch to a wearable provider belongs in this transaction.

Use `mood_entries` as the authority for V2 observations. The legacy `labels` path requires both a
request and a feature. Its cascading deletes must never remove an independent V2 diary entry. Keep
legacy rows readable and unscored. Preserve revisions under the original event and instrument.
Explicit deletion must invalidate derived exports and prevent a late job from restoring an entry.

- [#122](https://github.com/peterbucci/mood-platform/issues/122) owns the schema, migration, v1
  wording, anchors and timestamp contract.
- [#123](https://github.com/peterbucci/mood-platform/issues/123) owns persistence, replay, edit and
  delete behavior. [#107](https://github.com/peterbucci/mood-platform/issues/107) owns Quick Capture.
- [#141](https://github.com/peterbucci/mood-platform/issues/141) shares the
  [questionnaire registry](../research/questionnaires/README.md) between Expo and the API.
  PostgreSQL pins the digest of each release and keeps all revisions bound to that instrument.
- [#124](https://github.com/peterbucci/mood-platform/issues/124) stores [pending submissions](frontend/README.md#offline-check-ins)
  in protected native storage. Foreground retries send the original payload with its stable
  event ID.
- [#125](https://github.com/peterbucci/mood-platform/issues/125) schedules opt-in
  [local reminders](frontend/README.md#check-in-reminders) on the device. The API joins
  prompt metadata, skips and submissions by owner and prompt ID, in any arrival order.
  The [timing report](../apps/backend/diary.md#prompt-timing-report) tracks missed
  opportunities without creating empty diary entries or deciding study enrollment.

### 2. Sync readings and build snapshots

The [worker](../apps/backend/app/worker.py) leaves historical Fitbit requests untouched.
Diary snapshot jobs wait by default. The [stored-reading extractor](backend/README.md#diary-worker)
receives just the owner and observation cutoff. Job completion alone cannot establish model
eligibility.

The API starts [Google Health consent](backend/google-health.md) for the authenticated owner.
The system browser returns to a single callback. Short-lived, single-use state binds the
response to the owner and PKCE binds the code to the server's request. The server encrypts
access and refresh tokens at rest and serializes refreshes. The client reads only local
[connection status and permissions](backend/README.md#wearable-status). Disconnecting
removes local access while preserving diary and Fitbit history. The server defaults to consent only.

The [offline replay](backend/README.md#replay-synthetic-wearable-readings) for
[#126](https://github.com/peterbucci/mood-platform/issues/126) uses a dated read interface for
synthetic steps, heart rate and sleep. It runs independently of the worker and live configuration.

The [opt-in sync](backend/google-health.md#try-a-live-sync) runs on a separate thread in the
worker, even with no diary jobs. Each signal uses an owner-scoped PostgreSQL advisory lock.
Credential rotation commits independently of ingestion. Each page must use the original grant.
Before committing, the worker checks that grant again under a row lock and discards the batch if
access changed. Readings and the successful checkpoint commit together. Repeated readings retain
first receipt. Corrections append a revision. Both Google Health and synthetic replay use the
same normalized reading contract for steps, heart rate and sleep.

For [#127](https://github.com/peterbucci/mood-platform/issues/127) the
[repository](../apps/backend/app/repositories/wearable_repository.py) selects the latest
revision available at `observed_at`. The [extractor](../apps/backend/app/services/features/snapshot.py)
summarizes completed minutes for steps and heart rate, with separate coverage and freshness
checks. A late reading can inform a later observation. For
[#128](https://github.com/peterbucci/mood-platform/issues/128), `diary-window-v2` also selects
the [last completed main sleep](backend/README.md#previous-night-sleep) by end time and
availability. It keeps bedtime spread and valid-night counts separate from predictors.
For [#129](https://github.com/peterbucci/mood-platform/issues/129), the
[v3 predictor contract](backend/README.md#predictor-contract) validates the three wearable
inputs at extraction and read time. The [history baseline](../apps/backend/diary.md#prior-answers-for-history)
uses earlier, eligible prompt revisions independently of the sensor job.

The [wearable display contract](frontend/README.md#wearable-signal-definitions) for
[#104](https://github.com/peterbucci/mood-platform/issues/104) has its own version.
In a snapshot, `signals.steps.value` counts steps across the observed minutes.
The research input `predictors.steps_per_observed_minute` is a rate. Changing a display
label leaves the API, predictor list and study eligibility unchanged.
The [backend test](../apps/backend/tests/test_wearable_signal_contract.py) and
[mobile test](../apps/frontend/src/utils/wearableSignals.test.ts) check the same
[synthetic examples](../apps/frontend/src/utils/fixtures/wearableSignals.json).

**Regression example.** A check-in starts at 10:00. A 09:55 reading first received at 10:02 is
ineligible even if the job runs at 10:05. Replaying after a noon sync must produce the original
inputs. Changing only the current ratings, emotions or notes must also leave the inputs unchanged.

For [#170](https://github.com/peterbucci/mood-platform/issues/170), a second
[completed view](backend/README.md#late-wearable-readings) can include that 09:55 reading
after a fixed 24-hour wait. Both views end measurement at the original observation. The
completed view has separate storage, validation and a later availability cutoff. A 10:01
sample belongs to neither view. Existing entries and retrospective responses receive no
new follow-up. Only the original view supplies prospective predictors.

For [#171](https://github.com/peterbucci/mood-platform/issues/171), saving an eligible check-in
can request an early Google Health import. The worker checks stored readings first and shares
requests across check-ins with gaps in the same signal. The app can show the 09:55 reading as
**Received after check-in** before the 24-hour deadline. This preview stays out of both saved
snapshots and the research export.

### 3. Read history and evaluate offline

At launch the [mobile app](frontend/README.md#app-shell) checks for a readable owner key
for the configured server before mounting the navigator. An enrolled device can start offline.
Otherwise, **Connect your diary** requires [owner verification](backend/owner-access.md#enroll-a-device)
before continuing. This also applies after a browser reload.

A direct link takes priority over an eligible reminder tap, followed by the local
[start screen](frontend/README.md#choose-a-start-screen) preference and finally Diary.
Old Requests and Features preferences fall back to Diary. Their links still open read-only
history. When Check in opens first, Diary sits underneath it in the navigation stack.
Returning from the background keeps the current screen and draft.

Trends uses the [diary summary](../apps/backend/diary.md#diary-summary) for the last 7, 14 or
30 local dates. A single query returns all synced entries for the owner in event order.
The chart shows one rating at a time from the current questionnaire. Other versions remain
unscored on that chart. A range change or lost focus cancels an outstanding read. Returning
to the page or app and syncing pending check-ins refresh the selected period. Diary and Health
load [watch readings](../apps/backend/diary.md#watch-readings-in-the-app) on demand. Diary uses
the selected entry ID. Health requests the latest check-in without fetching the answers.
The server checks each result against its receipt cutoff and the original measurement window.
Opening a reading or checking watch status never starts a provider sync. Health keeps earlier
Fitbit readings and requests read-only. Historical categories stay unscored.

[Trends](frontend/README.md#how-to-read-trends) counts distinct local dates and individual
answers from the current questionnaire. Each question keeps its own daily markers for
answered, skipped and absent days. Older categories remain counts only. The separate
[watch coverage](../apps/backend/diary.md#watch-coverage) panel reads aggregate counts on
demand for the same dates and zone. The history list and rating plot make no sensor queries.

The [draft research plan](../research/README.md) tracks [#136](https://github.com/peterbucci/mood-platform/issues/136).
Keep the instrument in `questionnaires/`, the feasibility and prospective plans in `protocols/`,
and only publishable aggregates in `results/`. The data dictionary defines export fields, time
semantics and provenance. Export a private, versioned dataset keyed by stable event ID. Keep
outcomes separate from allowlisted predictors. Use only prior answers and revisions available
at the cutoff for history features.

The [offline H6 export](../research/data-dictionary.md#offline-personal-features) pairs
each frozen real-time vector with earlier readings from the same owner and source. It
computes personal means and deviations without changing the stored snapshot, the
check-in path or the inputs to the primary comparison.

The excluded two-week feasibility pilot tests burden and interpretation. Freeze the protocol after
feasibility and before the separate prospective study. For the proposed eight weeks, develop on
weeks 1–3, validate forward on weeks 4–6 and reserve weeks 7–8. Keep local days intact. Freeze
models and comparisons before scoring. Compare the history and time baseline (M3) with the same
inputs plus wearable data (M6) on matched events. Report error in rating points, coverage and
fallback performance separately for each outcome. Activation and pleasantness are primary. Energy
and stress are secondary. An inconclusive result is valid.

## Cleanup priorities from the baseline review

These observations describe [the reviewed revision](https://github.com/peterbucci/mood-platform/tree/e565a230505e25d924410febecb43e5617e06f6d).
They are static findings. Measure runtime effects before claiming improvements.

1. **Protect real data.** Verify [owner access](backend/owner-access.md) and rotation before
   collecting personal records. Use a dedicated demo database. The current seed script
   deletes matching records by default. Check backups and restore procedures before migration.
2. **Unify feature logic.** All 22 top-level helpers in
   [shared.py](../apps/backend/app/services/features/shared.py) have private counterparts in
   [the builder](../apps/backend/app/services/fitbit_feature_builder.py). Steps and heart rate use
   different paths. Lock down parity with fixtures, then converge on timestamp-aware helpers.
   Preserve historical extractor versions for replay.
3. **Reduce repeated work.** The baseline polled the request queue and fetched snapshots
   to recover labels. The current app loads historical requests without polling. The
   [summary regression test](../apps/backend/tests/test_diary_summary.py) checks query
   counts against increasing history sizes and dense months with more than 100 entries.
4. **Prune with evidence.** The production import graph from the Expo entry point misses the
   dashboard copies of `FeatureMetadataCard`, `FeatureSectionCard` and `FeatureValueRow`. The detail
   page uses the corresponding files in `components/features/`. Review `mood/MoodLabelCard.tsx`
   separately because a test still uses it. Confirm imports, type checks and screen tests before
   deletion. Keep the Docker entry shim, historical migrations, fixtures and linked screenshots.
5. **Consolidate tests.** Fifteen backend test modules repeat the temporary database and Alembic
   setup. Move common setup into pytest fixtures while preserving per-test isolation. The new
   mobile workflow runs TypeScript, Jest and an Android bundle check.
