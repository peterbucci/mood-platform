# Evaluation plan

**Draft 0.2 · Proposed before feasibility.** Freeze these choices with the
[prospective protocol](protocols/prospective.md). Estimate each outcome separately. Treat adjacent
ratings as equally spaced for error calculation and report rank correlation as a complement.

## Inputs available when answering begins

Use only the following input groups. Keep raw readings and prior answers scoped to this study.

- **Time** includes sine and cosine of local time of day and a weekend indicator.
- **History** includes the most recent eligible prior value of the target, hours since that
  observation and a missing-history indicator. Require the answer and any revision used to reach
  the server by the cutoff. Use training medians for missing numeric history. If no training value
  exists, omit that feature in the fold.
- For **activity and heart rate** over the last 30 completed UTC minutes, use steps per observed
  minute and mean beats per minute. Require at least 24 valid minute buckets per signal with a
  latest sample within five minutes of cutoff. Deduplicate by signal and source interval. Use
  one mean per minute for heart rate. A recorded zero-step minute counts as observed.
- For **sleep**, use minutes asleep in the latest completed main session ending in the previous
  24 hours. Exclude naps. Resolve multiple main sessions by latest end then stable source ID.
  Require a valid duration and a known end time. Defer HRV and resting heart rate pending verified
  access, semantics and coverage.

For observation start `t`, let `end` be `t` rounded down to the minute and `start` be 30 minutes
earlier. Include activity and heart rate points in `[start, end)` and whole minute buckets
within those bounds. For sleep require a session ending in `(t - 24 hours, t]`. Use the latest
revision available by `t` for the default `real_time` view, even on replay. Verify support for
the planned groups before launch and freeze the supported set.

## Model configurations

| ID  | Inputs or rule                                               |
| --- | ------------------------------------------------------------ |
| M0  | Target median computed on training observations only         |
| M1  | Last eligible available answer for this target, otherwise M0 |
| M2  | Time                                                         |
| M3  | Time and history                                             |
| M4  | Absolute wearable features                                   |
| M5  | Absolute wearable features and time                          |
| M6  | Absolute wearable features, time and history                 |

For M2–M6 use ridge regression with an unpenalized intercept. Select the penalty from 0.1, 1 and
10 by lowest pooled forward-validation mean absolute error (MAE) per target and model, preferring
the larger penalty on ties. Fit imputation, standardization and constant-column removal using
only the current training fold. Clip every prediction to [1, 7] without rounding. Use no model
selection on reserved scores.

## Time splits and matching

1. Develop on weeks 1–3. Validate on weeks 4, 5 and 6 in turn, each time training on all earlier
   weeks. Keep entire local days together. Require training labels to be available before each
   fit. Run deterministic synthetic tests covering predictable, noisy, misaligned, late and absent
   sensors before collection.
2. Refit on weeks 1–6. Freeze configurations, feature sets, scoring code and manifest before
   week 7. Keep weeks 7–8 and any approved extension inaccessible to development commands.
   Earlier responses can enter later history in chronological replay under the same availability
   rules. Do not retrain during evaluation.
3. For the primary comparison fit and score all seven configurations on identical eligible events
   with support for all frozen wearable groups. Retain the same event IDs across the four targets.
   Separately fit diary-only M0–M3 on all eligible training responses and report on all eligible
   evaluation responses. Include the sensor-free comparison even with no wearable access.
4. For the full-coverage comparison, use the matched wearable model when all signals are supported.
   Otherwise use the all-eligible M0 for M4, M2 for M5 and M3 for M6. Compare against all-eligible
   M3. Record one prediction per analysis set, model, target and event, with fallback flags. Derive
   every table and chart from these private records. Report how often each fallback was needed.

## Paired estimates and interpretation

For each matched event subtract M6 absolute error from M3 absolute error. Average these differences
over events. Positive values mean fewer rating points of error with wearables. Report each model's
MAE, root mean squared error, Spearman correlation using average ranks when both series vary,
matched counts, eligible coverage, daily differences and weekly direction. Mark undefined metrics
as unavailable.

Resample the local days containing paired events with replacement 5,000 times, using seed 136
and the same draws for both models. Keep all within-day event pairs intact. Recompute the
event-weighted difference per draw and report the 2.5th and 97.5th percentiles. With few days or
persistent between-day dependence, these intervals are descriptive and can be unstable.

Apply the [sufficiency rules](protocols/prospective.md) first. Propose **0.25 rating points** as
the smallest useful mean MAE reduction. For each primary outcome require that margin, a positive
lower interval bound and improvement in both original held-out weeks to recommend adding sensors
for that outcome. If a week has no matched responses, consistency is unresolved. Report the two
primary outcomes separately and require both for an overall primary success claim. A precise gain
below the margin has limited practical value. Report uncertainty crossing zero or the margin
explicitly. Show secondary and exploratory results regardless of direction, with no significance
claims or selection of a winning outcome.

## Effect of sync delay

After the 24-hour receipt windows close, repeat scoring with the separate `completed` view.
This estimates how much information arrived too late for use at check-in. Keep every measurement
window and freshness test anchored to the original start. Resolve revisions by each view's
receipt cutoff. Later corrections can remove support as well as restore it.

1. Fix the eligible event IDs, original ratings, local-day splits, time and prior-answer inputs
   from the prospective analysis. Reuse its preprocessing, fitted models and M3 baselines.
   Never use completed values to fit, select or update a prospective model.
2. For each period report the fraction of eligible events supported in each view by signal and
   across all required signals. Count events supported by both, by either view alone and by
   neither. Break down omissions and identify unfinalized records separately.
3. On events supported by both views, score the same M6 twice and report each MAE relative
   to the same matched M3. Pair by event and target. Subtract completed absolute error from
   real-time absolute error and report the mean difference in rating points using the same
   day resampling. Positive values favor the completed view.
4. Repeat on all eligible events using the full-coverage fallback rules independently in each
   view. For example, an event gaining support uses all-eligible M3 in real time and M6 with
   completed inputs. Report fallback counts and both errors against all-eligible M3. Keep
   unresolved gaps in the denominator. If paired scoring lacks support, report coverage alone.

Keep this comparison separate from the prospective conclusions. A gain with delayed data
cannot establish that the same gain was available when the participant started answering.

## Exploratory comparisons

- To assess **H5**, add each supported group alone to M3 and remove it alone from
  M6. Report paired MAE changes relative to the corresponding reference. Correlated signals can
  share predictive information.
- To assess **H6**, compare absolute M6 with M6 plus each current value minus its mean over the
  preceding seven complete local days. Use the same local 30-minute window for each day of
  activity and heart rate. For sleep, use one main session per prior wake date, excluding the
  current session. Require at least five valid reference days. Preserve raw support counts
  and missing reasons. Exclude ambiguous or missing clock windows around zone changes.
  A separate 30-day deviation requires 20 valid days.
  Defer that comparison if the first folds cannot support it. Keep rates of change out of
  the planned comparison pending a separate coverage review.

Use the same folds, ridge family, day resampling and matched cases for each pair. Apply the
same M3 fallback to both sides of a pair outside common support. Build references from earlier
measurements available at the relevant cutoff, never from full-study averages. Mark comparisons
with inadequate support inconclusive. The study cannot test population-level personalization.

### Personal baselines for H6

The offline [feature extractor](../apps/backend/app/services/features/baselines.py)
implements `personal-baselines-v1`. For each eligible observation use its frozen
`diary-window-v3` real-time vector as the raw comparison. Take the mean of valid daily
values with equal weight per day. Subtract that mean from the current value in the same
units. For example, a synthetic 85 bpm observation against five valid 70 bpm daily means
gives a seven-day deviation of +15 bpm. Four valid days yield no seven-day deviation.

- Anchor both lookbacks to the preceding 7 or 30 calendar dates in the fixed study zone.
  A partial enrollment date and any reference crossing the study start are ineligible.
  Gaps consume their slots. A 30-day mean has its own 20-day threshold.
- Match steps and heart rate to the same local clock time on each date. Use the same
  30 completed minutes, source, minimum 24 observed minutes and five-minute freshness
  rule as the current value. Preserve seconds at the freshness boundary. Skip missing,
  repeated or offset-changing windows. A normal window on a 23- or 25-hour day can qualify.
- Use at most one eligible main sleep per prior wake date, taking the latest end and then
  the lowest record ID within the same source. Exclude the current sleep's entire wake date
  even when the person checked in before today's main sleep ended.
- Use only revisions received by the **current observation start**, including earlier
  measurements uploaded before that deadline. Resolve corrections before testing membership
  in a reference window. Never use the later completed view or a mean fitted to the study.
- Keep the raw vector when the device zone differs from the study zone, suppressing the
  derived comparison. Exclude mismatched reference zones. For Google imports the configured
  IANA zone is recorded, so unrecorded travel cannot be inferred from the sensor data.

An optional exploratory rate is the change per local day from the immediately preceding
matched window or consecutive main-sleep wake date. It requires both values, never crosses
a missing day and uses calendar days even when elapsed hours change. It is disabled in the
default [feature groups](data-dictionary.md#offline-personal-features).
