# Research data dictionary

**Draft 0.1.** The [diary contract](../apps/backend/diary.md) defines persistence. The tables here
define the planned private research export. The [prompt timing report](../apps/backend/diary.md#prompt-timing-report)
provides operational counts and a provisional timing check. Normalized sensor readings and
the study export pipeline still require implementation.

The [private rating export](../apps/backend/diary.md#export-selected-ratings) rejects selections
containing pilot records. It returns the current revision of each selected entry, including
partial answers. For study scoring use the original outcomes required by the
[prospective protocol](protocols/prospective.md).
Preserve each [questionnaire definition](questionnaires/README.md) and its SHA-256 in the
manifest. Combining versions requires an explicit rule for the entire set and protocol approval.

## Observations and audit fields

Use one owner-scoped event per record. Join by stable ID and assert identical ordering before
converting outcomes and predictors to arrays. Keep a separate prompt log so missed opportunities
never require empty observation rows.

| Field                                            | Meaning and use                                                                                                                    |
| ------------------------------------------------ | ---------------------------------------------------------------------------------------------------------------------------------- |
| Study ID and phase                               | Separate pilot, rehearsal and prospective sources before any feature computation.                                                  |
| Event ID and client event ID                     | Server UUID for joins and owner-scoped client UUID for retries. Neither is a predictor.                                            |
| `schema_version`, `questionnaire_version`        | Storage version 1 and instrument ID `v1` for the initial questionnaire. Legacy records remain unscored.                            |
| `source`, `prompt_id`                            | Personal, prompt or retrospective capture. A prompt requires its own UUID.                                                         |
| `scheduled_at`, `delivered_at`                   | Scheduler instant and observed delivery instant. Missing delivery stays null.                                                      |
| `observed_at`, `time_zone`                       | Start of an active check-in or explicitly recalled instant. Store the UTC instant in `entry_at` and retain the original IANA zone. |
| `answered_at`, `received_at`                     | Device submission and immutable first server receipt. The latter maps to `created_at` for schema 1.                                |
| `clock_quality`                                  | Trusted, unknown or suspect. Check sync evidence against the protocol.                                                             |
| `revision`, `revised_at`                         | Initial revision 1, then successive versions with server correction times. Keep original observation and questionnaire identity.   |
| `pleasantness`, `activation`, `energy`, `stress` | Four independent outcome columns. Integers 1–7 or null. Match the [instrument](questionnaires/v1.md).                              |
| Optional details                                 | Emotion selections, notes, activity, social setting and location category stay outside the model dataset.                          |
| Completion and eligibility                       | Derive four-answer completeness separately from protocol eligibility, exclusion reason and sensor support.                         |

## Prompt audit

Join synchronized opportunities by owner and prompt ID. Preserve the window number,
scheduled UTC instant, original zone, questionnaire version and any observed delivery,
start, skip or cancellation times. Keep unknown delivery separate from absence of a
response. An expired opportunity had no start by its deadline. An incomplete one had a
start but no submission by its deadline. Recheck both after offline uploads. Count skips
separately and never impute ratings for any of these outcomes.

Keep clock comparisons, response delays and exclusion reasons for audit only.
`timing_eligible` applies [proposed timing rules](protocols/prospective.md#one-response-per-prompt)
to a linked response. Study inclusion still requires the frozen sampling plan, study phase,
instrument and original outcome. Exclude pilot, rehearsal, deleted and unlinked records.
Enabling local reminders does not enroll a participant.

## Excluded feasibility export

Use [pilot protocol 1.0](protocols/measurement-pilot.md) and the dedicated private
`measurement-pilot-v1` export. The header carries the protocol version, questionnaire version
and SHA-256, pilot status, fully elapsed days and schedule deviation count. The server omits
the private schedule, random seed, installation ID, consent time and pilot boundaries.

| Field                                                                      | Meaning                                                                                                     |
| -------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------- |
| `day`, `window`                                                            | Day 1–14 in the enrollment zone and window 1–3. Weeks contain days 1–7 and 8–14.                            |
| `status`                                                                   | Outcome of a due opportunity. Pending, skipped, expired and incomplete prompts have no ratings.             |
| `delivered`                                                                | True means delivery was observed. False means unknown.                                                      |
| `timely`                                                                   | The response met the pilot delay limits. This confers no prospective eligibility.                           |
| `time_to_start_seconds`, `delivery_to_start_seconds`, `completion_seconds` | Delays from schedule and known delivery to start and from start to submission. Missing intervals stay null. |
| `ratings`                                                                  | Four original 1–7 ratings for a submitted response, including a late one, or null.                          |

This extract omits calendar dates, IDs and notes. The linked ratings still constitute private
data. Keep the extract out of all model inputs, reference histories, training, model selection
and holdout evaluation. Never treat a missing row as evidence of a skipped or disabled prompt.

## Predictors and provenance

For each signal record its source, unit, interval bounds, first availability of that revision,
support fraction, latest eligible instant, omission reason and extractor version. `fulfilled_at`
records when a worker completed its snapshot. It cannot establish when a reading was available.
Never infer zero from missing, stale, denied or unsupported readings.

The [evaluation plan](evaluation.md) allows only time features, eligible past answers and specific
wearable summaries. Keep identifiers, current answers and context, arbitrary sensor JSON, timing
after the cutoff, eligibility flags and outcome revisions out of the predictor matrix. Missing
history and sensor support determine the stated fallback rules.

**Synthetic example.** A 09:55 reading first available at 10:02 cannot contribute to an
observation begun at 10:00, even if the snapshot finishes at 10:05.

## Private run manifest

Record the protocol, questionnaire, schema, extractor and code versions, environment, input
fingerprint, owner-scoped event and revision keys, support and exclusion reasons, day assignments,
folds, preprocessing, feature lists, seeds and frozen model choices. Reject duplicated or
misaligned IDs, incompatible instruments, overlapping folds and later data. Repeated synthetic
runs with the same inputs must reproduce the same manifest and scores. Invalidate old manifests
and derived files after edits or deletions. Store private artifacts outside the checkout.
