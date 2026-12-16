import { featureReadings, formatReading } from "./featureFormatting";
import examples from "./fixtures/wearableSignals.json";
import { legacyReadings, signalDefinitions, snapshotReadings } from "./wearableSignals";

it("uses the same definitions and units for archived and current readings", () => {
  const current = snapshotReadings(examples.current);
  const legacy = legacyReadings(examples.legacy.data);
  expect(legacy.map((item) => item.definition)).toEqual(current.map((item) => item.definition));
  expect(legacy.map(formatReading)).toEqual(["1,234", "72.5 bpm", "7h 08m"]);
  expect(current.map(formatReading)).toEqual(["0", "72.5 bpm", "7h 08m"]);
  expect(snapshotReadings(examples.missing).map(formatReading)).toEqual(["N/A", "N/A", "N/A"]);
  expect(examples.current.signals.sleep.value).toBe(427.75);
});

it("keeps display keys and historical paths unique", () => {
  const keys = signalDefinitions.map((item) => item.key);
  const aliases = signalDefinitions.flatMap((item) =>
    item.legacy.map((alias) => (typeof alias === "string" ? alias : alias.path))
  );
  expect(new Set(keys).size).toBe(keys.length);
  expect(new Set(aliases).size).toBe(aliases.length);
});

it("uses one row per archived measurement, preserves zero and separates rolling windows", () => {
  const data = {
    activity: { steps_count: 0, stepsCount: 501 },
    steps: { count: 501 },
    heart_rate: { resting_hr: null },
    resting_heart_rate: { resting_bpm: "61" },
    derived: { stepsLast30m: 22, hrAvgLast15m: 84, sleepDurationLastNightHrs: 7.5 }
  };
  const { metrics, sections } = featureReadings(data);
  expect(metrics.map(({ value }) => value)).toEqual(["0", "7h 30m", "61 bpm"]);
  expect(sections.map(({ title, rows }) => [title, rows.map((row) => row.value)])).toEqual([
    ["Activity", ["0", "22"]],
    ["Heart rate and recovery", ["61 bpm", "84 bpm"]],
    ["Sleep", ["7h 30m"]]
  ]);
  expect(data.derived.sleepDurationLastNightHrs).toBe(7.5);
});

it("retains earlier aliases without treating percentages as fractions or flags as numbers", () => {
  const readings = legacyReadings({
    activity: { activeZoneMinutes: 21 },
    heart_rate: { avgBpm: 73.25 },
    derived: { restingHR: 62, caloriesOutToday: 906, isWeekend: false, dayOfWeek: 0 },
    sleep: { totalSleepMinutes: 420, sleepEfficiencyPct: 1 },
    hrv: { daily_rmssd: 32.5, coverage: 0.8 }
  });
  expect(
    Object.fromEntries(readings.map((row) => [row.definition.key, formatReading(row)]))
  ).toEqual({
    "active-minutes": "21 min",
    "average-hr": "73.25 bpm",
    "resting-hr": "62 bpm",
    "calories-burned": "906 kcal",
    weekend: "No",
    "day-of-week": "Sunday",
    "sleep-duration": "7h 00m",
    "sleep-efficiency": "1%",
    hrv: "32.5 ms"
  });
  expect(readings.find((row) => row.definition.key === "hrv")?.coverage?.fraction).toBe(0.8);
});

it("accepts old flat step counts without treating an arbitrary nested value as steps", () => {
  expect(featureReadings({ steps: 1000 }).metrics).toMatchObject([
    { key: "steps", value: "1,000" }
  ]);
  expect(featureReadings({ steps: { value: 99 } }).metrics).toEqual([]);
});

it("does not turn invalid legacy values into measured zeroes or label private data", () => {
  for (const steps of [null, false, " ", "0x0", NaN, Infinity, -5, [7], { raw: 7 }]) {
    expect(featureReadings({ activity: { steps } }).metrics).toEqual([]);
  }
  const privateData = {
    notes: ["private"],
    clientFeatures: { steps_count: 1500 },
    activity: { token: "private", movement_summary: 22, access_key: 9 },
    derived: { locationClusterOneHot_private: 1 },
    hrv: { coverage: 1 },
    predictors: { steps_per_observed_minute: 9 },
    metadata: { hour_of_day: 7 }
  };
  expect(featureReadings(privateData)).toEqual({ metrics: [], sections: [] });
  expect(featureReadings(Object.create({ steps: 22 })).metrics).toEqual([]);
});
