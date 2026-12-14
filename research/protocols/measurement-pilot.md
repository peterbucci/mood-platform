# Measurement feasibility pilot

**Draft 0.1 · Excluded from prospective analysis · No collection has started**

## Before the first prompt

- Complete the [pilot prerequisites](https://github.com/peterbucci/mood-platform/issues/142),
  verify owner-only access and test deletion, backup, offline replay and prompt handling.
  No wearable connection is necessary.
- Ask the participant to opt in to the schedule and private measurement log. Describe stored
  fields, retention, deletion and the right to pause or withdraw. Respect quiet hours and
  notification denial. Use neutral lock-screen text. No predicted mood appears before answering.
- Record the instrument version, time zone, three non-overlapping waking windows, randomization
  seed and decision thresholds privately. Freeze this plan before observing pilot responses.

## For 14 days

Schedule one uniformly random minute in each enabled local window each day, up to 42 opportunities.
Keep the schedule independent of earlier answers. Do not replace missed prompts. Use the
[v1 questions](../questionnaires/v1.md) with no preselected values. A prompted completion needs
all four responses. Allow skips and partial personal entries without filling missing scores.

Count unique scheduled prompts, known deliveries, unknown deliveries, timely completions,
late completions, skips, incomplete attempts and expirations by window and week. Record disabled
windows separately. Use all scheduled prompts as the response denominator, including unknown
deliveries. Apply the [proposed delay limits](prospective.md) when counting timely responses.
Track median and 90th-percentile delays from schedule and known delivery to start, and start to
submission. Measure time to the fourth rating separately if instrumented. Otherwise report the
submission time as a proxy that includes optional details.

For each item report counts by rating, distinct values, range and percentage at each endpoint.
Compare activation and energy using paired differences, the fraction of unequal ratings and
Spearman correlation when defined. Ask the participant at the end of each week how they would
describe feeling anxious while exhausted and relaxed while energized. Ask which wording was
confusing, whether prompts were intrusive and whether the schedule is sustainable. There are
no prescribed ratings for these examples.

## Proposed decision criteria

The pilot can proceed to the main study when it meets all four criteria.

- At least 30 prompts were scheduled over 12 or more days. At least 70% were completed on time,
  with at least 50% in each of the three windows. Each window needs at least eight opportunities.
- The median duration is at most 15 seconds for the required questions, with a target of roughly
  10–15 seconds. If only submission time is available, assess the same limit on that proxy and
  investigate optional-field burden before changing wording.
- Each item uses at least three distinct values and fewer than 80% of answers land at one
  endpoint. The participant can explain the difference between activation and energy and
  considers the burden acceptable. Correlation alone cannot show that two items are interchangeable.
- No unresolved privacy, duplicate, lost-entry or timestamp defect affects interpretation.

If a criterion fails, document whether wording, schedule, an atypical fortnight or software
could explain it. Refine and repeat the affected pilot before proceeding, or defer the study.
Version any material questionnaire change and repeat feasibility with that version. Record a
dated proceed, refine or stop decision with aggregate evidence. The pilot assesses usability and
interpretation only. Exclude **all** pilot rows from prospective outcomes, predictors, historical
baselines, training, tuning, validation and final evaluation.
