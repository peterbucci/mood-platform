# The diary contract

The single owner's authoritative record is `mood_entries`. A watch, sensor request, feature
or successful synchronization is never a prerequisite. New clients use `/diary`. The original
`POST /moods` still accepts categorical records, and `/labels` still annotates legacy features.
Neither legacy path supplies numerical training targets. Migrate clients before retiring them.

## What an observation means

Use the exact [questionnaire v1](../../research/questionnaires/v1.md). A rating of 4 means a
person deliberately chose 4. Omission and JSON null leave that answer unknown. Require integer
values in 1–7. Reject numeric strings, booleans and fractions before PostgreSQL can coerce them.

| API name | Database and meaning |
| --- | --- |
| `id`, `client_event_id` | Server UUID and stable device UUID. Uniqueness is per owner and client ID. The server supplies the owner. |
| `schema_version`, `questionnaire_version` | Storage shape 1 and instrument `v1`. Schema 0 retains its categories and a null instrument. |
| `observed_at` | `entry_at`. First active answer interaction, or the explicitly experienced time for a retrospective entry. This is the prediction cutoff. |
| `answered_at` | Device completion instant, no earlier than the experience. |
| `received_at` | `created_at`. First accepted server submission, never a retry or edit time. A legacy row exposes only its existing creation time. |
| `time_zone`, `clock_quality` | Original IANA zone plus unknown (default), trusted or suspect. Keep UTC instants and original zone across travel and daylight saving transitions. Never infer synchronization from the device clock. |
| `source`, `prompt_id` | Personal or retrospective entries omit the prompt. A prompt response requires a UUID, unique for the owner, and four ratings. Skips are separate rows with no answers. |
| `pleasantness`, `activation`, `energy`, `stress` | Independent nullable small integers. Personal entries require at least one rating or detail. |
| `emotions`, `activity`, `social`, `location`, `note` | A set of original vocabulary words across categories, optional categorical context and up to 2,000 characters. No coordinates. See [the accepted values](app/schemas/diary.py). |
| `revision`, `revised_at` | Original revision 1. Corrections archive the previous answers in `mood_revisions` with the server replacement instant. |
| `complete`, `eligibility` | Computed at read time. Four answers can be complete while eligibility remains unevaluated. The study protocol makes the final decision. |

Prompt scheduling and observed delivery belong to the prompt lifecycle (#125). Unknown delivery
remains unknown. Retain late, offline and suspect-clock entries for the diary. Evaluate timing
limits separately. Preserve the event ID, original times, source and instrument on every retry.
Never infer a missing time from a server receipt or a scheduled reminder.

## History, sensors and deletion

Schema 0 rows keep their IDs, times, categories, words and feature foreign keys. The separate
`labels` table remains visible through legacy feature history with its original request and feature
links. A label creation time is not evidence of an experience time. The migration upgrades in place,
so repeated runs never copy these annotations or duplicate the observations. Existing cascade
rules for deleting a request and its labels do not affect an independent v1 observation.

A pending `mood_snapshots` row identifies an entry and extractor version, separately from legacy
requests. Record `fulfilled_at` only with a finished snapshot. An eligible sensor revision must
have been measured **and available to this system** by observation start. The time a worker
finishes cannot change this rule. Never pass the current answers, emotions, note or context to
the extractor. Prior answers are limited to versions already received at the relevant cutoff.

Deletion physically removes the observation, revisions and pending or completed snapshots.
Keep only owner, entry and client IDs and deletion time in `mood_deletions`. Reject resubmission
of that event. Future dataset exports must track dependencies by entry ID and revision, check
for invalidations before reuse and purge affected private copies. The server cannot erase
a previously downloaded file. No dataset exporter ships with this migration.

## HTTP examples

Use the [owner bearer header](../../docs/backend/owner-access.md) on every route. The following
synthetic body for `POST /diary` deliberately leaves energy and stress unanswered.

```json
{
  "questionnaire_version": "v1",
  "client_event_id": "dc906439-9f08-46b4-b7e6-8e7e15751687",
  "source": "personal",
  "observed_at": "2026-07-07T10:00:00-04:00",
  "answered_at": "2026-07-07T10:00:12-04:00",
  "time_zone": "America/New_York",
  "pleasantness": 6,
  "activation": 3,
  "emotions": ["Happy", "Tired"]
}
```

| Operation | Response |
| --- | --- |
| POST `/diary` | 201 with the current observation. An identical retry returns its existing ID and timestamps, including after corrections. A conflicting or deleted client ID returns 409. |
| GET `/diary?limit=20&offset=0` | An array of observations ordered by observation time and ID, newest first. Limit 1-100. |
| GET `/diary/{id}` | The current observation. Missing or foreign IDs return 404. |
| PATCH `/diary/{id}` | Send `{"expected_revision": 1, "stress": 2}`. Omitted fields stay unchanged. Use null to clear a nullable field. Stale revisions return 409. |
| DELETE `/diary/{id}` | 204 after deleting the entry and its dependents. |
| POST `/diary/prompts/{prompt_id}/skip` | 204 with no body, including retries. A conflicting answer or skip returns 409. |

Invalid questionnaires, values and corrections return 422. The worker can process pending
jobs through an injected extractor that receives only the owner and observation cutoff. The
integration test uses synthetic inputs. No live diary extractor is configured until the stored
measurement pipeline is available (#127 and #132). Pending jobs do not delay history or edits.

## Migration and rollback

Use a verified backup and a disposable rehearsal database. Stop writers before a schema change.
Run `python -m alembic -c apps/backend/alembic.ini upgrade head` from the repository root.
Revision `20261214_000019` follows `20260309_000018`. Compare original IDs, counts, timestamps
and foreign keys before restarting writers. Supply the existing application encryption key.

A downgrade to `20260309_000018` locks the affected tables and refuses to proceed if there are
new observations, revisions, snapshot jobs, deletion records or skips. On refusal retain the
compatible schema and roll the app forward. Restore a backup only as a deliberate recovery
operation with a plan for subsequent records. Never clear those rows to enable a downgrade.
