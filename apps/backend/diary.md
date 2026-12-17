# The diary contract

The single owner's authoritative record is `mood_entries`. A watch, sensor request, feature
or successful synchronization is never a prerequisite. New clients use `/diary`. The original
`POST /moods` still accepts categorical records, and `/labels` still annotates legacy features.
Neither legacy path supplies numerical training targets. Migrate clients before retiring them.

## What an observation means

Use the [questionnaire release](../../research/questionnaires/README.md) displayed at capture.
The initial release is [v1](../../research/questionnaires/v1.md). A rating of 4 means a person
deliberately chose 4. Omission and JSON null leave that answer unknown. Require integer values
in 1–7. Reject numeric strings, booleans and fractions before PostgreSQL can coerce them.

| API name                                             | Database and meaning                                                                                                                                                                                 |
| ---------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `id`, `client_event_id`                              | Server UUID and stable device UUID. Uniqueness is per owner and client ID. The server supplies the owner.                                                                                            |
| `schema_version`, `questionnaire_version`            | Storage shape 1 and the original instrument ID. Schema 0 retains its categories and a null instrument.                                                                                               |
| `observed_at`                                        | `entry_at`. First active answer interaction, or the explicitly experienced time for a retrospective entry. This is the prediction cutoff.                                                            |
| `answered_at`                                        | Device completion instant, no earlier than the experience.                                                                                                                                           |
| `received_at`                                        | `created_at`. First accepted server submission, never a retry or edit time. A legacy row exposes only its existing creation time.                                                                    |
| `time_zone`, `clock_quality`                         | Original IANA zone plus unknown (default), trusted or suspect. Keep UTC instants and original zone across travel and daylight saving transitions. Never infer synchronization from the device clock. |
| `source`, `prompt_id`                                | Personal or retrospective entries omit the prompt. A prompt response requires a UUID, unique for the owner, and four ratings. Skips are separate rows with no answers.                               |
| `pleasantness`, `activation`, `energy`, `stress`     | Independent nullable small integers. Personal entries require at least one rating or detail.                                                                                                         |
| `emotions`, `activity`, `social`, `location`, `note` | Optional emotion words, context categories and a note of up to 2,000 characters for v1. No coordinates. See [the accepted values](app/questionnaires/registry.json).                                 |
| `revision`, `revised_at`                             | Original revision 1. Corrections archive the previous answers in `mood_revisions` with the server replacement instant.                                                                               |
| `complete`, `eligibility`                            | Computed at read time. Four answers can be complete while eligibility remains unevaluated. The study protocol makes the final decision.                                                              |

Retain late, offline and suspect-clock entries for the diary. Evaluate timing separately in
the [prompt report](#prompt-timing-report). Preserve the event ID, original times, source and
instrument on every retry. Never infer a missing time from a server receipt or schedule.

The [native queue](../../docs/frontend/README.md#offline-check-ins) can deliver a submission
after a restart or a questionnaire upgrade. A lost response can also cause the client to
repeat a successful POST. Return the existing entry with its original `received_at` and keep
one snapshot job per entry and extractor version. Removing a pending copy on the device stops
future attempts. Removing an accepted entry requires a separate `DELETE /diary/{id}`.

Each revision inherits the entry's immutable questionnaire ID. Replays and corrections use
its original completion rules and choices. Reusing an event ID with a different registered
version returns 409. A PATCH cannot change the version. If the API cannot verify a stored
definition against the database digest, affected reads, edits and exports return 503.

## Diary summary

The owner can request `GET /diary/summary?end_date=2026-03-12&days=7&time_zone=America%2FNew_York`.
All three parameters are required. Choose 7, 14 or 30 calendar days through the inclusive
`end_date` in the specified IANA zone. The example covers March 6 through March 12. The UTC
interval runs from March 6 at 05:00 inclusive to March 13 at 04:00 exclusive because daylight
saving time starts during that week. The viewing zone leaves the original capture zone intact.

The response contains `start_date`, `end_date`, `time_zone` and `rows`. One owner-scoped query
selects the current revision of every matching diary entry, ordered by `observed_at` and ID.
Late receipt, edits and watch uploads never move a check-in into another day. Each row includes
the ID, UTC observation time, local date, revision, schema and questionnaire versions, source,
four nullable ratings and the two legacy label fields. Legacy categories stay unscored.
Notes, context, prompt IDs and sensor data are excluded. Open the individual entry for details.

An empty period returns an empty array. Invalid ranges return 422. An unverifiable questionnaire
release returns 503. The [regression test](tests/test_diary_summary.py) compares each period
against local calendar dates, enforces one summary query at both fixture sizes and reports
warm 30-day request timings under `DIARY_SUMMARY_BENCH`.

### Watch coverage

Expanding **Watch readings** in Trends calls the owner-only
`GET /diary/watch-coverage?end_date=2026-03-12&days=7&time_zone=America%2FNew_York`.
Use the same date parameters and boundaries as the diary summary. The response contains
`start_date`, `end_date`, `time_zone`, `total`, `steps`, `heart_rate`, `sleep` and `pending`.

One query streams the owner's schema 1 check-ins across questionnaire versions, including
entries without snapshots. Each contributes once to `total`. Each validated original signal
with a value contributes once to its count, including partial coverage and measured zeros.
`pending` counts supported original snapshots still awaiting processing. Missing, unsupported
and invalid snapshots contribute no signal counts. Later previews and completed follow-ups
are excluded. The endpoint returns no individual readings, starts no sync and makes no
research eligibility decisions. See the [coverage tests](tests/test_watch_coverage.py).

## History, sensors and deletion

Schema 0 rows keep their IDs, times, categories, words and feature foreign keys. The separate
`labels` table remains visible through legacy feature history with its original request and feature
links. A label creation time is not evidence of an experience time. The migration upgrades in place,
so repeated runs never copy these annotations or duplicate the observations. Existing cascade
rules for deleting a request and its labels do not affect an independent v1 observation.

A pending `mood_snapshots` row identifies an entry and extractor version, separately from legacy
requests. Record `fulfilled_at` only with a finished snapshot. A real-time sensor revision must
have been measured **and available to this system** by observation start. The time a worker
finishes cannot change this rule. Never pass the current answers, emotions, note or context to
the extractor. Prior answers are limited to versions already received at the relevant cutoff.

Deletion physically removes the observation, revisions and pending or completed snapshots.
Keep owner, entry and client IDs, deletion time and any prompt ID in `mood_deletions`. Reject
resubmission of that event or a second response to the same prompt. Future dataset exports
must track dependencies by entry ID and revision, check for invalidations before reuse and
purge affected private copies. The server cannot erase a previously downloaded file.

### Prior answers for history

Call [`history_at`](app/services/features/history.py) separately for each target. Supply the
owner-scoped repository, observation cutoff, rating name, frozen questionnaire version and
explicit IDs qualified for this study and phase. An empty selection has no history. The reader
checks the instrument digest, linked prompt, timing and clock evidence, and pilot exclusion.
Personal, retrospective, legacy and deleted entries cannot supply the baseline.

Observation and submission must both precede the cutoff. First server receipt and any
correction used may equal the cutoff. For each event, the first revision replaced **after**
the cutoff was still current then. Use the live revision when no such archive exists. The
most recent qualifying observation wins, with descending event ID breaking ties. If a 09:00
response arrives at 09:10 and is corrected at 10:30, a 10:00 prediction uses the original
value with an age of one hour. Replaying at 10:00 after the edit gives the same inputs.

Only `inputs.previous_value`, `inputs.age_hours` and `inputs.missing` enter the separate
baseline. Without a qualifying response the first two are null and the flag is true. Keep
the event ID, as-of revision and availability in provenance. Record the current revision at
build time for every dependency in the private manifest. Before reuse, check
`DiaryRepository.manifest_current` and rerun study selection. An edit or deletion invalidates
dependent exports, history features, splits and model results. Discard affected copies and
rebuild at the original cutoffs from retained revisions. Deletion also removes the event
from earlier history on rebuild. The server cannot recall downloaded copies.

## HTTP examples

Use the [owner bearer header](../../docs/backend/owner-access.md) on every route. The following
synthetic body for `POST /diary` deliberately leaves energy and stress unanswered.

```json
{
  "questionnaire_version": "v1",
  "client_event_id": "dc906439-9f08-46b4-b7e6-8e7e15751687",
  "source": "personal",
  "observed_at": "2026-12-14T10:00:00-05:00",
  "answered_at": "2026-12-14T10:00:12-05:00",
  "time_zone": "America/New_York",
  "pleasantness": 6,
  "activation": 3,
  "emotions": ["Happy", "Tired"]
}
```

| Operation                              | Response                                                                                                                                                                  |
| -------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| POST `/diary`                          | 201 with the current observation. An identical retry returns its existing ID and timestamps, including after corrections. A conflicting or deleted client ID returns 409. |
| GET `/diary?limit=20&offset=0`         | An array of observations ordered by observation time and ID, newest first. Limit 1-100.                                                                                   |
| GET `/diary/{id}`                      | The current observation. Missing or foreign IDs return 404.                                                                                                               |
| GET `/diary/{id}/readings`             | [Watch readings in the app](#watch-readings-in-the-app) for one observation.                                                                                              |
| GET `/diary/readings/latest`           | The same display for the latest non-legacy check-in, or null.                                                                                                             |
| GET `/diary/{id}/snapshot`             | [Saved watch readings](#saved-watch-readings) for one observation. Missing or foreign entry IDs return 404.                                                               |
| GET `/diary/{id}/snapshots`            | [Real-time and completed readings](#compare-watch-readings) for one observation.                                                                                          |
| POST `/diary/snapshots/export`         | [Private paired sensor export](#compare-watch-readings) for selected observations.                                                                                        |
| PATCH `/diary/{id}`                    | Send `{"expected_revision": 1, "stress": 2}`. Omitted fields stay unchanged. Use null to clear a nullable field. Stale revisions return 409.                              |
| DELETE `/diary/{id}`                   | 204 after deleting the entry and its dependents.                                                                                                                          |
| POST `/diary/prompts/sync`             | 200 with server time and conflicting prompt IDs.                                                                                                                          |
| GET `/diary/prompts/report`            | 200 with per-window counts and timing for each synchronized prompt.                                                                                                       |
| POST `/diary/prompts/{prompt_id}/skip` | 204 with no body, including retries. An answered prompt returns 409.                                                                                                      |
| POST `/diary/ratings/export`           | 200 with selected ratings and the definitions used at capture.                                                                                                            |

Invalid questionnaires, values and corrections return 422. The worker can process pending
jobs through an injected extractor that receives only the owner and observation cutoff. The
integration test uses synthetic inputs. The [stored-reading worker](../../docs/backend/README.md#diary-worker)
is opt-in. Live ingestion remains separate. Pending jobs do not delay history or edits.

### Saved watch readings

`GET /diary/snapshots/latest` selects the owner’s latest non-legacy check-in by observation
time, or returns null if there is none. Health can request it without downloading diary answers
or notes. A check-in with no readings never falls back to an earlier one.

`GET /diary/{id}/snapshot` reads the owner's stored result for that entry without starting a
job or contacting a provider. A 200 response includes `entry_id`, the original observation
time as `cutoff` and a `status`.

- `pending` means the job is waiting. The default extractor setting leaves jobs pending.
- `unavailable` means there is no job, more than one version, or no safe way to verify the
  stored result against this entry. Only completed `diary-window-v3` results can supply readings.
- `missing` means the job finished with no measured values. A measured zero still counts.
- `partial` means at least one value was measured, with a gap or incomplete coverage.
- `available` means all three readings have full coverage.

For pending and unavailable results, `signals` is null. Verified results include the extractor
version, window bounds and [display fields](app/schemas/diary_snapshot.py) for steps, heart
rate and sleep, including source, coverage and missing reasons. The response excludes diary
answers, raw provider data and model inputs. Study eligibility is assessed separately.

### Watch readings in the app

`GET /diary/{entry_id}/readings` and `GET /diary/readings/latest` read only the owner's
local data. Neither starts a sync. Missing, deleted or foreign IDs return 404. The latest
route selects by observation time even when the newest entry has no readings.

The response adds `watch_status` to the [snapshot fields](#saved-watch-readings). It is
null when no follow-up applies. Otherwise `steps`, `heart_rate` and `sleep` each have a
`state` and a boolean `received_later`. A partial value can appear while a signal waits.

- `ready` means the reading meets the freshness and coverage thresholds.
- `waiting` and `temporary_error` allow automatic updates for up to 24 hours from
  observation start. Unresolved readings become `expired` even if the worker is offline.
- `disabled`, `denied`, `unsupported`, `reconnect_required` and `disconnected` explain
  why the app cannot expect another reading.

For eligible check-ins the display can include a [worker preview](../../docs/backend/README.md#late-wearable-readings)
and then the finalized follow-up under the same grant. The original measurement window
stays fixed. A value first available after observation start has `received_later: true`.
The snapshot routes and research export never read the preview.

### Compare watch readings

`GET /diary/{id}/snapshots` returns `entry_id`, the current answer `revision`, `observed_at`,
`retrospective` and two independently verified views. The response omits the answers and
predictor vectors. A missing, deleted or foreign entry returns 404.

- `real_time` freezes the readings available by observation start. The singular `/snapshot`
  and `/snapshots/latest` routes continue to use this view.
- `completed` uses the same observation time, measurement windows, freshness and coverage
  rules. Its `availability_cutoff` is 24 hours after observation start. For example, a
  measurement from 09:58 first received at 10:04 can contribute here for a 10:00 check-in.
  A 10:01 measurement is outside both views. The worker records the actual `finalized_at`
  separately. An offline upload or worker restart cannot extend the cutoff.

Each view has its own [reading status](#saved-watch-readings). A new non-retrospective
`diary-window-v3` check-in has a separate `diary-completed-v1` follow-up. While pending, it
has no signals. Earlier entries without this follow-up and intentionally retrospective
responses show `completed.status` as `unavailable`. Reading or editing an entry never
requests wearable data or replaces a saved snapshot.

Send the same [entry ID selection](#export-selected-ratings) to `POST /diary/snapshots/export`
for a private `wearable-snapshots-v1` export. Its `default_view` is `real_time`. Rows are
ordered by observation time then ID. Each view adds `ineligibility_reason` and a
`predictors` object containing only verified numeric sensor inputs. Missing inputs stay
absent and a measured zero is preserved. Pending, unavailable and retrospective views
have empty predictor objects. Keep ratings, timing metadata and missing reasons out of
sensor inputs. See the [data dictionary](../../research/data-dictionary.md).

The request fails as a whole for a missing, deleted or foreign ID (404), legacy categories
or pilot exclusions (409) and invalid selections (422). Match ratings by entry ID and
revision, recheck the manifest before reuse and discard obsolete copies after an edit or
deletion. Export again after pending views finalize.

## Prompt sync

The [native app](../../docs/frontend/README.md#check-in-reminders) sends reminder metadata
separately from answers. Send `POST /diary/prompts/sync` with up to 100 distinct prompt
UUIDs per request, a device timestamp and the installation's random `device_id`. For example,
this synthetic request records a scheduled opportunity with no observed delivery.

```json
{
  "device_id": "32f13f7a-475b-48c8-b76b-b05d0b35a51f",
  "device_time": "2026-12-14T13:15:00Z",
  "events": [
    {
      "prompt_id": "24c5783a-d53d-4b1d-9cca-e0e7ef212832",
      "window": 1,
      "scheduled_at": "2026-12-14T14:30:00Z",
      "time_zone": "America/New_York",
      "questionnaire_version": "v1",
      "delivered_at": null
    }
  ]
}
```

Use window 1, 2 or 3 and an IANA zone. Send timestamps with explicit offsets. Reuse the
same prompt ID to add optional `delivered_at`, `started_at` and `cancelled_at` instants.
Retries preserve the earliest observed value of each field. Omission or null leaves previous
evidence intact. Neither scheduling nor tapping establishes when the OS delivered a reminder.

The response includes `server_time` and a `conflicts` array. Reusing a prompt ID with a
different device, window, schedule, zone or instrument leaves that prompt unchanged and
returns its ID in the array. Other valid events still sync. With a device ID, even an empty
`events` array records a clock comparison. Omitting the ID leaves clock evidence unavailable.

Submit all four ratings through `POST /diary` with `source` set to `prompt` and the same
`prompt_id`, or use the skip route. Only one answer or skip can succeed per owner and
prompt. Either may arrive before the schedule. A prompt ID alone creates no scheduled
opportunity. Turning reminders off or deleting a diary entry leaves independent scheduling
metadata in `diary_prompts` and clock comparisons in `prompt_clock_checks`. These private
records have no automatic server expiry.

## Prompt timing report

`GET /diary/prompts/report` returns `generated_at`, counts for each of the three `windows`
and one row in `rows` per synchronized prompt. Rows carry UTC timestamps, the original zone,
status, `expires_at`, `timing_eligible` and `exclusions`. The response omits ratings, notes
and device IDs. Keep the report private.

The first deliberate questionnaire interaction sets `started_at`. Use the earlier of
the synchronized start and the entry's original `observed_at` when both exist, so reopening
a draft cannot reset the clock. Measure `time_to_start_seconds` and
`time_to_answer_seconds` from schedule, `delivery_to_start_seconds` from observed delivery
to start and `completion_seconds` from start to answer. Missing endpoints leave durations
null. Recompute the report after delayed uploads using the original event times.

- `scheduled` counts opportunities due by report time, excluding cancelled and deleted
  rows. Split these into `delivered` and `unknown_delivery`. Count cancellations separately
  and exclude deleted rows from all counts. `pending` includes future prompts.
- After the start deadline, an unanswered prompt with no start is `expired`. Once started,
  a prompt without a submission becomes `incomplete` after two minutes. `missing` sums these
  two counts. An explicit skip is `skipped`. None supplies a mood value.
- `completed` counts submitted responses, including `late` ones. `timely` counts responses
  within the limits and in chronological order. Clock and instrument checks can still
  exclude a timely response.

The [draft protocol](../../research/protocols/prospective.md#one-response-per-prompt)
allows 0–15 minutes from schedule to start and, when delivery is known, 0–10 minutes
from delivery to start. Known delivery must fall between schedule and start. Allow
0–2 minutes to answer and 0–24 hours from answer to first server receipt. Exceeding any
upper limit makes the response late. Keep it in the diary.

The provisional `timing_eligible` flag also requires matching questionnaire versions,
a clock comparison on that installation in the preceding 24 hours with absolute offset at
most 60 seconds and no known clock discontinuity. A later sync cannot verify an earlier
observation. Study enrollment, phase, frozen instrument and final eligibility require
separate review.

## Measurement pilot

The [14-day pilot](../../research/protocols/measurement-pilot.md) is opt-in and owner-only.
The ordinary diary and reminder APIs never start a pilot.

| Method and path                | Effect                                                                                                                                     |
| ------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------ |
| GET `/diary/pilot/current`     | Latest pilot ID, state, dates, time zone, questionnaire version and elapsed calendar days, or null.                                        |
| POST `/diary/pilot/start`      | Record consent and sampling plan for one phone. A replay of the same live plan returns the existing pilot.                                 |
| POST `/diary/pilot/{id}/stop`  | Record withdrawal once. Leave diary entries and reminder preferences intact.                                                               |
| GET `/diary/pilot/{id}/export` | Private `measurement-pilot-v1` input to [offline review](../../docs/getting-started.md#questionnaire-pilot). Withdrawal blocks the export. |

Start requires literal `consent: true`, the reminder `device_id`, IANA `time_zone`,
`questionnaire_version` of `v1` and [reminder preferences](../frontend/src/reminders/schedule.ts)
including the seed, quiet hours and three enabled windows. Sync tomorrow's three prompts
first. The server checks the version, zone and allowed minutes. A missing or conflicting
schedule returns 409. Store the frozen plan and consent privately. Count 14 local days from
the next midnight in the original zone. The status never returns the seed or installation ID.

The export includes only due, uncancelled opportunities on that installation during
the pilot. It omits deleted responses, notes, identifiers, calendar dates and sensor data.
Each row gives a relative day and window, outcome, timing and the original four ratings
when submitted. A later correction cannot replace the original response. Check deviations
against the private log. Mixed instruments or duplicate day/window slots block export for
review. The local analysis reads a versioned snapshot. Rerun it after offline sync or
deletion and discard obsolete private copies.

## Export selected ratings

Send 1–100 distinct owner entry IDs to `POST /diary/ratings/export`. For example, use the
server-assigned `id` from a successful submission in place of this synthetic ID.

```json
{ "entry_ids": ["69741054-c43d-468f-a7bc-91716d117ea7"] }
```

The response contains three fields.

- `rows` gives the current revision, entry ID, questionnaire version, UTC observation time
  and four ratings for each entry, ordered by time then ID, oldest first. Missing ratings stay
  null. The export omits the owner's notes, emotions, context and sensor data.
- `questionnaires` includes each distinct definition and its SHA-256. Match each row's
  `questionnaire_version` to `definition.version`.
- `pooling_rule` is null for a single version. A mixed export includes the explicit
  compatibility rule and its reason for the exact set of versions.

The entire request fails with 404 for a missing, deleted or foreign entry, 409 for legacy
categories, incompatible versions or pilot exclusions, and 422 for an invalid selection.
Exclude any entry observed or answered during participation, plus answers linked to a
prompt scheduled during participation, even if uploaded late. Hold unlinked prompted
answers after pilot start until their schedule syncs. Withdrawal preserves exclusions up
to the stop time. These same checks invalidate private manifests. Store the response
privately. It may include partial or retrospective entries. The
[study dataset](../../research/data-dictionary.md) requires additional eligibility checks
and original outcomes.

## Migration and rollback

Use a verified backup and a disposable rehearsal database. Stop writers before a schema change.
Run `python -m alembic -c apps/backend/alembic.ini upgrade head` from the repository root.
Revision `20261214_000019` follows `20260309_000018`. Revision `20261214_000020` registers
the v1 digest in `questionnaire_versions` and binds existing entries without rewriting answers.
Revision `20261214_000021` adds prompt schedules, clock comparisons and a nullable prompt ID
on deletion records. It leaves earlier observations and skips without invented schedules.
Revision `20261214_000022` adds an empty `measurement_pilots` table. No existing owner
is enrolled. Downgrade refuses to discard even a withdrawn pilot and its exclusion period.
Compare original IDs, counts, timestamps and foreign keys before restarting writers. Supply
the existing application encryption key.

Downgrading to `20261214_000020` locks the affected tables and stops if any prompt schedule,
clock comparison or deletion record with a prompt ID exists.

Downgrading to `20261214_000019` is blocked once any later questionnaire is registered, even
if all its submissions are still pending on devices.

A downgrade to `20260309_000018` locks the affected tables and refuses to proceed if there are
new observations, revisions, snapshot jobs, deletion records or skips. On refusal retain the
compatible schema and roll the app forward. Restore a backup only as a deliberate recovery
operation with a plan for subsequent records. Never clear those rows to enable a downgrade.
