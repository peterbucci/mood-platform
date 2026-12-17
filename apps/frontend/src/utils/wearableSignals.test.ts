import examples from "./fixtures/wearableSignals.json";
import { displayVersion, legacyReadings, snapshotReadings, unknownSignal } from "./wearableSignals";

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

it.each([{ coverage: 0 }, { observed_minutes: 0 }])(
  "does not display a zero when the watch observed no time (%j)",
  (empty) => {
    const signals = { steps: { ...steps, ...empty } };
    expect(snapshotReadings({ ...current, signals })).toMatchObject([
      { value: null, missingReason: "malformed" }
    ]);
  }
);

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

it("groups additional measurements consistently without repeating known readings or exposing raw fields", () => {
  const recovery_time = { value: 7.5, unit: "minutes", source: "private", raw: "private" };
  const light_movement = { value: 0, unit: "steps", label: "private" };
  const signals = { recovery_time, steps, light_movement, steps_count: steps };
  const currentRows = snapshotReadings({ ...current, signals });
  const legacyRows = legacyReadings({
    steps_count: 0,
    signals: { steps, steps_count: steps, light_movement, recovery_time }
  });
  expect(currentRows).toMatchObject([
    { definition: { key: "steps" }, value: 0 },
    {
      definition: { key: "other-1", label: "Other reading 1", group: "other", unit: "steps" },
      value: 0,
      missingReason: null,
      source: null,
      coverage: null
    },
    {
      definition: { key: "other-2", label: "Other reading 2", group: "other", unit: "minutes" },
      value: 7.5
    }
  ]);
  expect(legacyRows.slice(1)).toEqual(currentRows.slice(1));
  expect(JSON.stringify(currentRows.slice(1))).not.toMatch(/private|light_movement|recovery_time/);
});

it("keeps unsupported or private summaries out of additional measurements", () => {
  const summary = { value: 5, unit: "minutes" };
  const signals = {
    diagnostics: summary,
    notes: summary,
    metadata: summary,
    provider_id: summary,
    account_number: summary,
    credential: summary,
    stress: summary,
    private_field: summary,
    arbitrary: 99,
    text: { ...summary, value: "5" },
    wrong_unit: { value: 1, unit: "private" },
    invalid_reading: { ...summary, value: NaN },
    denied: { ...summary, value: 0, missing_reason: "denied" },
    unobserved: { ...summary, value: 0, coverage: 0 }
  };
  expect(snapshotReadings({ ...current, signals })).toMatchObject([
    { definition: unknownSignal, value: null, missingReason: "unsupported" }
  ]);
  expect(legacyReadings({ signals, recovery_time: summary, meta: { signals } })).toEqual([]);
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
