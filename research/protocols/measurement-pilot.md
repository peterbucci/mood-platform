# Measurement feasibility pilot

**Protocol 1.0 · N-of-1 · 14 calendar days · Excluded from prospective analysis**

Can one person answer four distinct questions quickly and consistently during ordinary days?
This pilot tests burden and understanding. It cannot establish psychometric validity or clinical
usefulness. No wearable connection is required. Collection and a launch decision are pending.

## Before the first prompt

1. Complete the [prerequisites](https://github.com/peterbucci/mood-platform/issues/142).
   With synthetic records, verify [owner isolation](../../docs/backend/owner-access.md),
   backup and restore, deletion and [offline replay](../../docs/getting-started.md#test-offline-capture-on-android).
   On the intended phone, confirm **Check-in reminders** appears in **Settings**.
   [Test a real notification](../../docs/getting-started.md#test-local-reminders) with the
   screen locked. Check neutral wording, a single entry after repeated taps and a skip
   with no entry. Resolve failures before starting. Keep rehearsal data separate.
2. Review what the phone and server [retain](../../apps/backend/diary.md#history-sensors-and-deletion).
   The owner controls diary entries, including deletion. The server retains the consent,
   schedule, prompt and exclusion records. Agree privately on retention and disposal of backups,
   exports and feedback. Store them securely outside Git, shared folders, screenshots and logs.
3. On one phone, [set up reminders](../../docs/frontend/README.md#check-in-reminders).
   Enable three non-overlapping waking windows, set quiet hours and allow notifications.
   Wait for all three of tomorrow's windows to sync. Record the date and code revision
   privately. Review the [v1 release](../questionnaires/README.md) and criteria below.
4. Obtain separate, voluntary consent for the [questionnaire pilot](../../docs/getting-started.md#questionnaire-pilot).
   In **Settings**, open **Questionnaire pilot**, choose **Review pilot** and read the terms.
   Only **I agree, start tomorrow** schedules participation. The server records the protocol,
   questionnaire, installation, time zone, windows, random seed and consent time. Use
   **Refresh pilot** to confirm the dates. Reminders alone never enroll anyone.

## During the 14 days

Day 1 starts at the next midnight in the enrollment time zone. Count through the end of day 14
in that zone, including daylight-saving changes. Each enabled waking window gets one uniformly
random minute outside quiet hours, up to 42 opportunities. Draws are independent of prior answers.
Never replace a miss. Open the app daily to sync and extend the rolling schedule, and reopen it
after travel. Privately log disabled windows, unexpected timing, pauses, travel and other changes
when they occur. Respect notification denial and quiet hours throughout.

Rate **pleasantness, emotional activation, subjective energy and perceived stress** for the
present moment, each from 1 to 7. Start with four blank controls and no prediction. Save all
four explicit ratings for a prompted completion or skip the prompt. A partial personal entry
is fine. It cannot fill in a missed response. Optional details may take additional time.

**Turn off reminders** pauses future alerts. The end date stays fixed. To withdraw while
scheduled or active, use **Stop pilot** and
**Confirm withdrawal**. This blocks pilot export and leaves diary entries and the reminder
preference in place. Delete unwanted diary entries separately and discard private exports
and feedback after withdrawal. Never reuse a stopped pilot in a later study.

### End of days 7 and 14

Ask these questions in private before reviewing the numerical results. Keep brief notes in
a private copy of the [decision worksheet](../results/measurement-pilot-template.md).

- In your own words, how does emotional activation differ from energy?
- Imagine being anxious while exhausted. Then imagine feeling relaxed while energized.
  How would you think through the two questions in each situation? There is no prescribed answer.
- Which words or scale points were hard to use? Did optional details slow you down?
- When did reminders feel intrusive? Would this schedule be sustainable for eight weeks?

## Review the completed pilot

After day 14, allow pending answers to sync and check the final response deadlines. From the
repository root, run `python scripts/review_pilot.py` for the latest pilot. For an existing
private export, run `python research/measurement_pilot.py PATH` with a file outside the checkout.
Keep even the aggregate output private until [disclosure review](../results/README.md).

- Count due prompts for the enrolled phone and instrument by week and window. Exclude cancelled
  and deleted records. Count known and unknown deliveries, timely and late responses, skips,
  incomplete attempts and expirations. Divide responses by **all scheduled opportunities**
  in that group, including unknown deliveries. An absent opportunity could have several causes.
  Reconcile gaps and deviations with the private log. Never infer a mood or assume a disabled window.
- Apply the [delay limits](prospective.md#one-response-per-prompt) as fixed here. Start within
  0–15 minutes of schedule and, if delivery was observed, 0–10 minutes of delivery. Delivery
  must fall between schedule and start. Submit within 0–2 minutes of starting. First receipt
  must follow submission by 0–24 hours. Review clock defects separately from this timing measure.
- Review the median and 90th percentile from schedule and known delivery to first interaction
  and from first interaction to submission. The last interval includes optional details and
  serves as a proxy for time to the fourth rating. Review interval counts and investigate any
  negative intervals omitted from the summaries.
- Use the first submitted four ratings, including late responses, to review each item's counts,
  range, distinct values and fractions at 1 and 7. Compare activation and energy using paired
  differences, the fraction unequal and Spearman correlation when defined. Correlation alone
  cannot establish whether the participant understands the distinction.

## Decision criteria

Require all four criteria before proceeding to main-study preparation.

1. At least 30 scheduled prompts across at least 12 days. At least 70% were timely overall.
   Each of the three windows had at least eight opportunities and at least 50% timely responses.
2. Median duration is at most 15 seconds. Aim for roughly 10–15 seconds. Apply the same limit
   to the submission proxy and investigate optional-field burden before changing wording.
3. Each item uses at least three distinct ratings. For every item, fewer than 80% of responses
   are at 1 and fewer than 80% are at 7. The participant can explain activation and energy
   separately and considers the burden acceptable.
4. No unresolved privacy, duplicate, lost-entry or timestamp defect affects interpretation.

Document a dated **proceed**, **refine** or **stop** decision with aggregate evidence. If a
criterion fails or evidence is missing, investigate wording, schedule, unusual circumstances
and software. Refine and repeat the affected pilot or defer. [Version material changes](../questionnaires/README.md#release-a-change)
and repeat feasibility with that version. Proceeding still requires a separate prospective
protocol freeze and consent. Exclude every pilot row from outcomes, predictors, historical
baselines, training, tuning, validation and holdout evaluation.
