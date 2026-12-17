# Prospective N-of-1 protocol

**Draft 0.2 · Proposed limits pending feasibility · No study data collected**

## Launch decision

Complete the [measurement pilot](measurement-pilot.md) and
[readiness checks](https://github.com/peterbucci/mood-platform/issues/139). Obtain separate
opt-in for diary prompts and read-only wearable access. Verify owner isolation, withdrawal,
backup recovery and deletion. Rehearse missed prompts, delayed upload, credential renewal,
device restart, reconnect, edits and replay with excluded fixtures. Check that late readings
leave the real-time vector unchanged and that editing current answers leaves both views intact.

Before collection, date and freeze the protocol, instrument, accepted clock checks, windows,
candidate models, supported signals, [evaluation rules](../evaluation.md) and privacy plan.
Record a private launch decision. If no signal has verified semantics, timing and coverage,
run a separate diary-only study with M0–M3 and defer wearable claims. Record any unavailable
exploratory groups in advance.

## Sampling

Start a new study ID and collect 56 consecutive local calendar days. Draw one uniformly random
minute per enabled waking window in each of three non-overlapping windows daily. Freeze window
bounds and randomization seed before launch. The maximum is 168 scheduled opportunities.
Honor pauses, quiet hours and notification denial. Never issue replacement prompts to compensate
for missing answers. Record scheduled, disabled and missed counts separately.

Assign whole days using a fixed study IANA zone chosen at launch. Preserve the original device
zone and UTC instant. Respect local quiet hours during travel. Flag zone changes, weekday/weekend
and predeclared atypical periods privately before examining errors. Log changes in routine with
coarse flags only. Retain such days in the primary analysis if otherwise eligible.

## One response per prompt

Use the first submitted revision. Deduplicate retries by owner and client event ID. Quarantine
conflicting duplicates. Require a linked scheduled study prompt, the frozen questionnaire version,
four explicit integer ratings, a trusted clock and the timing checks below. The prediction cutoff
is the first active questionnaire interaction (`observed_at`). The remaining times are used for
eligibility and auditing.

- Start 0–15 minutes after schedule and, if delivery was observed, 0–10 minutes after delivery.
  Unknown delivery stays unknown. Report its count. A known delivery before schedule or after
  start is inconsistent and requires exclusion.
- Submit 0–2 minutes after start. Require first server receipt from 0–24 hours after submission.
  An offline answer can qualify with its original timestamps and trusted clock. Never substitute
  upload time for start time.
- For primary analysis require a recorded device-to-server clock comparison within 24 hours
  before start, absolute offset at most 60 seconds, and no known clock discontinuity. Treat
  unverifiable or suspect clocks as ineligible. A client-supplied flag alone cannot verify time.
- Keep skips, expired or incomplete prompts, out-of-window answers and unlinked, spontaneous,
  retrospective and legacy entries out of primary outcomes and history features. Summarize
  counts separately. Exclude pilot and rehearsal events completely. Never infer an answer.
- Use the original outcome for scoring. For history, use the latest version of a strictly earlier
  eligible response that had already reached the server by the cutoff. Exclude later corrections.
  On edits or deletion, invalidate affected exports and rebuild from retained revisions. Exclude
  deleted entries from every analysis and history window.

## Watch data received after the check-in

Freeze two [wearable views](../data-dictionary.md#predictors-and-provenance) for the same
observation. Use `real_time` for the prospective analysis. A revision must have reached the
server by `observed_at` to qualify. Keep this snapshot fixed even if extraction runs later.

For the separate [sync delay comparison](../evaluation.md#effect-of-sync-delay), allow
`completed` to use revisions first received through `observed_at` plus 24 elapsed hours.
An offline upload or worker restart cannot extend that deadline. Keep the same measurement
windows, freshness checks and original response. Late watch data does not change how the diary
response was collected. Exclude intentionally retrospective responses from both analyses.

Use only real-time coverage for sufficiency, stopping, model selection and primary claims.
Waiting for the final watch data adds no prompts or study days. Report the completed comparison
separately as a sensitivity analysis.

## Proposed sufficiency and stopping rules

A usable day contains at least one eligible response. A matched response has an eligible outcome
and support for all frozen primary wearable groups. Coverage equals matched divided by eligible.
Evaluate counts separately in the development, validation and reserved periods.

- Require at least 14 usable days and 30 eligible responses in **each** three-week development
  and validation period. Require at least 20 matched responses in each for wearable comparisons.
- In the reserved period require at least 10 usable days and 24 eligible responses. For wearable
  comparisons require at least 18 matched responses over at least 9 days. Require at least 60%
  coverage in each period. Report per-signal omission reasons even when coverage passes.
- For each outcome require at least three different ratings in development and at least two
  in the reserved comparison set, with no one rating above 90% in either. Apply this check at
  final scoring. Failure makes that target inconclusive. Never extend based on the ratings.

If development or validation counts fail, report the affected comparison as inconclusive.
Before opening reserved outcomes or scores, use counts and coverage alone to check the last
period. If insufficient, append **one** 14-day block under the identical frozen schedule and
models. Keep weeks 7–8 in the reserved set. Never move held-out days into training. Recheck the
same minimums on the full reserved set once. If unmet, report insufficient evidence. Stop for
withdrawal or an unresolved privacy or integrity incident regardless of counts. Record deviations
and affected days without revising thresholds after unblinding.
