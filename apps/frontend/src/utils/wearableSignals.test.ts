import examples from "./fixtures/wearableSignals.json";
import { displayVersion, snapshotReadings, unknownSignal } from "./wearableSignals";

// Backend tests reproduce both examples with the stored-reading extractor.
const { current, missing } = examples;
const { steps, heart_rate, sleep } = current.signals;

it("maps each summary to a stable definition and keeps precision and coverage separate", () => {
  expect(displayVersion).toBe("wearable-display-v1");
  const readings = snapshotReadings(current);
  expect(
    readings.map(({ definition }) => {
      const { key, group, label, unit, valueType, format } = definition;
      return [key, group, label, unit, valueType, format];
    })
  ).toEqual([
    ["steps", "activity", "Steps", "steps", "number", "count"],
    ["average-hr", "heart", "Average heart rate", "bpm", "number", "number"],
    ["sleep-duration", "sleep", "Sleep duration", "minutes", "number", "duration"]
  ]);
  expect(readings).toMatchObject([
    {
      value: 0,
      missingReason: null,
      coverage: { fraction: 0.8, observedMinutes: 24 },
      source: { name: "test-watch", latestAt: steps.latest_at, availableAt: steps.available_at }
    },
    { value: 72.5, missingReason: null },
    { value: 427.75, missingReason: null, coverage: { fraction: 1, observedMinutes: null } }
  ]);
});

it("shows the step total even when research uses a rate or excludes the record", () => {
  const signals = { steps: { ...steps, value: 120 } };
  const snapshot = { ...current, signals, predictors: { steps_per_observed_minute: 5 } };
  expect(snapshotReadings(snapshot)).toMatchObject([{ value: 120 }]);
  expect(snapshotReadings({ ...snapshot, analysis_eligible: false, predictors: {} })).toEqual(
    snapshotReadings(snapshot)
  );
});

it("keeps missing, denied and unsupported readings distinct from zero", () => {
  expect(snapshotReadings(missing)).toMatchObject([
    { definition: { key: "steps" }, value: null, missingReason: "absent" },
    { definition: { key: "average-hr" }, value: null, missingReason: "denied" },
    { definition: { key: "sleep-duration" }, value: null, missingReason: "unsupported" }
  ]);
});

it.each(["stale", "insufficient_coverage"])("retains a measured value marked %s", (reason) => {
  const signals = { heart_rate: { ...heart_rate, missing_reason: reason } };
  expect(snapshotReadings({ ...current, signals, predictors: {} })).toMatchObject([
    { value: 72.5, missingReason: reason }
  ]);
});

it("never uses research eligibility, predictors or private fields to fill readings", () => {
  const snapshot = {
    ...missing,
    analysis_eligible: true,
    predictors: { ...current.predictors },
    note: "private",
    signals: { ...missing.signals, steps: { ...missing.signals.steps, raw: { value: 9 } } }
  };
  expect(snapshotReadings(snapshot)).toEqual(snapshotReadings(missing));
  expect(snapshot.predictors).toEqual(current.predictors);
});

it("rejects invalid values and units even when another signal is valid", () => {
  const signals = {
    steps: { ...steps, value: false },
    heart_rate: { ...heart_rate, unit: "seconds" },
    sleep
  };
  expect(snapshotReadings({ ...current, signals })).toMatchObject([
    { value: null, missingReason: "malformed" },
    { value: null, missingReason: "malformed" },
    { value: 427.75, missingReason: null }
  ]);
});

it("reports unknown signals once without leaking their keys, values or private fields", () => {
  const signals = {
    private_field: { value: 123, source: "private" },
    diagnostics: { payload: "private" }
  };
  expect(snapshotReadings({ ...current, signals })).toEqual([
    {
      definition: unknownSignal,
      value: null,
      missingReason: "unsupported",
      coverage: null,
      source: null
    }
  ]);
});

it("supports earlier windows without inventing sleep or its coverage and skips unknown versions", () => {
  const v1 = { extractor_version: "diary-window-v1", signals: { steps, heart_rate } };
  expect(snapshotReadings(v1)).toEqual(snapshotReadings(current).slice(0, 2));
  const v2 = {
    extractor_version: "diary-window-v2",
    signals: { ...v1.signals, sleep: { ...sleep, coverage: undefined } }
  };
  expect(snapshotReadings(v2)[2]).toMatchObject({ value: 427.75, coverage: { fraction: null } });
  expect(snapshotReadings({ ...current, extractor_version: "diary-window-v99" })).toEqual([]);
  expect(snapshotReadings({ signals: current.signals })).toEqual([]);
});
