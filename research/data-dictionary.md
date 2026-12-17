# Research data dictionary

**Draft 0.2.** The [diary contract](../apps/backend/diary.md) defines persistence. The tables here
define the planned private research export. The [prompt timing report](../apps/backend/diary.md#prompt-timing-report)
provides operational counts and a provisional timing check. The wearable export supplies
sensor inputs separately. Building and validating the full study dataset remains planned.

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

Use the private `POST /diary/snapshots/export` response with `format` set to
`wearable-snapshots-v1` and `default_view` set to `real_time`. Join its `rows` to original
outcomes within one owner by `entry_id`. Check `revision` for edits and `retrospective`
for intentional recall. Count each event once, with two views at the same `observed_at` (`t`).
Both use the `diary-window-v3` extractor. Record the view alongside each prediction.

| View                               | Receipt deadline (inclusive) | Research use                                                     |
| ---------------------------------- | ---------------------------- | ---------------------------------------------------------------- |
| `real_time`                        | `t`                          | Frozen inputs for primary prospective prediction                 |
| `completed` (`diary-completed-v1`) | `t` plus 24 elapsed hours    | [Sync delay comparison](evaluation.md#effect-of-sync-delay) only |

Keep `extractor_version`, `window_start` and `window_end` fixed. The completed view has a
separate `completion_version`. For each source record select the highest revision available
by that view's `availability_cutoff`, then check its measurement time. An identical retry
retains first receipt. The worker's `finalized_at` can fall after the receipt deadline.
Neither processing time nor diary upload time can extend it.

Check `status` before reading `signals` or `predictors`. An unfinished or unavailable view
has no usable inputs. Never substitute the other view or relabel historical snapshots.
Keep `ineligibility_reason` for auditing. A populated vector alone cannot establish study
eligibility.

Keep the source, unit, latest measurement (`latest_at`), latest first receipt among contributing
revisions (`available_at`), coverage and `missing_reason` for each signal. Minute coverage is
observed minutes divided by 30. Sleep coverage is one for an eligible main session and zero
otherwise. A measured zero counts. Leave missing, denied or unsupported inputs absent.

Only `steps_per_observed_minute`, `mean_heart_rate_bpm` and `sleep_minutes` may enter the
wearable vector. Construct time and eligible prior answers separately under the
[evaluation plan](evaluation.md). Exclude current answers, notes, context, identifiers, raw
sensor records, coverage, view labels, prompt delivery and sync metadata from model inputs.

**Synthetic example in UTC.** For a 10:00 start, a 09:58 reading first received at 10:04 can
contribute only to `completed`, subject to the same coverage and freshness checks. A 10:01
measurement and a correction first received after 10:00 the next day are excluded from both.

## Offline personal features

For H6, use [`baseline_export`](../apps/backend/app/services/features/baseline_export.py)
against the owner's stored readings. Supply the prespecified eligible IDs in analysis order,
the aware study start, the fixed IANA study zone and an explicit live or synthetic source
selection. The caller remains responsible for prospective eligibility. The join rejects
missing, duplicate, pilot, legacy, retrospective, unfinished and incompatible selections.
It retains observations without usable sensor data for coverage and fallback accounting.
It never loads the participant's answers or queries the provider.

```python
from app.services.features.baseline_export import baseline_export

rows = baseline_export(
    repo, eligible_ids, study_start=start, study_zone=zone, google_only=True
)
for row in rows:
    groups = row.features.groups()
    raw = groups["raw"]
    seven_day_inputs = raw | groups["deviations_7d"]
```

Each row carries the entry ID and revision. Keep these and the feature cutoff, zones, study
start, extractor version and feature version in the private manifest. Under
`features.signals[signal]`, `seven` and `thirty` report valid and minimum days, counts of
omitted days by reason, the mean, deviation and any missing reason. A missing current value
prevents a comparison. The raw vector stays available independently of reference support.

Only the named numeric groups enter offline comparisons. `raw` uses the three original
predictor names. `means_7d`, `means_30d`, `deviations_7d` and `deviations_30d` add the
corresponding suffix to each supported column, for example `mean_heart_rate_bpm_deviation_7d`.
`groups(include_rates=True)` also returns `change_per_day`. Keep omitted columns missing,
never substitute zero. Apply the [paired support rules](evaluation.md#personal-baselines-for-h6)
before fitting or scoring. The study-wide split and model pipeline are separate work.

## Private run manifest

Record the protocol, questionnaire, schema, export, view, extractor and code versions.
Include availability cutoffs, finalization times, environment, input fingerprint, owner-scoped
event and revision keys, support and exclusion reasons, day assignments, folds, preprocessing,
feature lists, seeds and frozen model choices. Reject duplicated or misaligned IDs, incompatible
instruments, overlapping folds and data beyond each view's cutoffs. Repeated synthetic
runs with the same inputs must reproduce the same manifest and scores. Invalidate old manifests
and derived files after edits or deletions. Store private artifacts outside the checkout.
