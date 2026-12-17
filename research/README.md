# Does a wearable add information to this diary?

**Study plan 0.2 · Draft before feasibility · No results yet**

For one person, how much do steps, heart rate and sleep improve estimates of four self-reported
states at the moment a check-in begins? The reference model already knows the time and prior
answers. Each outcome has its own model and error in 1–7 rating points.

The primary analysis uses only information available as the check-in begins. A separate
[sync delay comparison](evaluation.md#effect-of-sync-delay) asks how coverage and error change
when the same watch measurements have up to 24 more hours to arrive.

## Questions

- **H1 and H2, primary.** Does adding wearable data lower mean absolute error for emotional
  activation (H1) and pleasantness (H2), each measured separately?
- **H3 and H4, secondary.** Does the same comparison improve estimates of subjective energy
  (H3) and perceived stress (H4)?
- **H5, exploratory.** How does the error change when each signal group is added or removed?
- **H6, exploratory.** Do deviations from the participant's own historical baselines improve
  estimates beyond absolute measurements?

## Study sequence

1. Complete the [phone checks and opt-in](../docs/getting-started.md#questionnaire-pilot).
   Test the [four questions](questionnaires/v1.md) in a separate
   [two-week feasibility pilot](protocols/measurement-pilot.md). No wearable is needed.
2. Review burden and interpretation with the [decision worksheet](results/measurement-pilot-template.md).
   Rehearse collection and export with synthetic fixtures.
   Record a launch decision and freeze the [prospective protocol](protocols/prospective.md),
   [data dictionary](data-dictionary.md) and [evaluation rules](evaluation.md) before enrollment.
3. Collect eight weeks of new data. Lock the fitted models before the reserved period. Run the
   frozen evaluation once and follow the [aggregate reporting guide](results/README.md).

Pilot protocol 1.0 fixes the feasibility criteria before the first response. The prospective
thresholds remain proposals. These design choices establish neither clinical significance nor
statistical power. Record each freeze with a dated protocol version, Git commit,
[questionnaire release](questionnaires/README.md) and rationale for changes. Keep personal logs
and datasets outside the repository and CI.

## Scope and limitations

The target is current self-report. Future forecasting requires a different cutoff and study.
Responses may cluster on similar days. Workload, travel or fatigue could change both how the
participant feels and whether they respond or wear the device. Report those gaps alongside
accuracy. This study cannot establish causes, clinical diagnoses, population performance or the
advantage of personalized over population models. A null or inconclusive result is informative.

The [study epic](https://github.com/peterbucci/mood-platform/issues/121) tracks implementation.
These documents describe planned procedures. No pilot, wearable access or measured improvement
is implied.
