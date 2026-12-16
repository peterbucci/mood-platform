import {
  extractFeatureMetadata,
  formatReading,
  formatTimestamp,
  groupReadings
} from "./featureFormatting";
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
  const sections = groupReadings(legacyReadings(data));
  expect(
    sections.map(({ title, summary, rows }) => [title, summary, rows.map(formatReading)])
  ).toEqual([
    ["Activity", "0 steps", ["0", "22"]],
    ["Heart rate and recovery", "61 bpm resting", ["61 bpm", "84 bpm"]],
    ["Sleep", "7h 30m", ["7h 30m"]]
  ]);
  expect(data.derived.sleepDurationLastNightHrs).toBe(7.5);
});

it("summarizes average heart rate when available and labels a resting fallback", () => {
  const heart = (avg_bpm: number | null) =>
    groupReadings(legacyReadings({ heart_rate: { resting_hr: 61, avg_bpm } }))[0];
  expect(heart(75)).toMatchObject({
    summary: "75 bpm",
    rows: [{ definition: { key: "average-hr" } }, { definition: { key: "resting-hr" } }]
  });
  expect(heart(null).summary).toBe("61 bpm resting");
});

it("orders groups independently of input order and counts only measured secondary readings", () => {
  const rows = legacyReadings({
    steps: 1,
    avg_bpm: 80,
    total_sleep_minutes: 30,
    derived: { isWeekend: false, hourOfDay: 9, rhrMean7d: 65, hrvRmssd7dAvg: null },
    signals: { recovery_time: { value: 7.5, unit: "minutes" } }
  });
  expect(groupReadings(rows.reverse()).map(({ title, summary }) => [title, summary])).toEqual([
    ["Activity", "1 step"],
    ["Heart rate and recovery", "80 bpm"],
    ["Sleep", "30 min"],
    ["About the day", "2 readings"],
    ["Your usual levels", "1 reading"],
    ["Other readings", "1 reading"]
  ]);
});

it("omits empty groups and keeps missing reasons without implying a measured zero", () => {
  expect(groupReadings([])).toEqual([]);
  expect(groupReadings(snapshotReadings(examples.missing))).toMatchObject([
    { title: "Activity", summary: "No reading", rows: [{ missingReason: "absent" }] },
    {
      title: "Heart rate and recovery",
      summary: "No reading",
      rows: [{ missingReason: "denied" }]
    },
    { title: "Sleep", summary: "No reading", rows: [{ missingReason: "unsupported" }] }
  ]);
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
  expect(groupReadings(legacyReadings({ steps: 1000 }))).toMatchObject([
    { summary: "1,000 steps", rows: [{ definition: { key: "steps" }, value: 1000 }] }
  ]);
  expect(legacyReadings({ steps: { value: 99 } })).toEqual([]);
});

it("does not turn invalid legacy values into measured zeroes or label private data", () => {
  for (const steps of [null, false, " ", "0x0", NaN, Infinity, -5, [7], { raw: 7 }]) {
    const readings = legacyReadings({ activity: { steps } });
    expect(readings.filter(({ value }) => value !== null)).toEqual([]);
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
  expect(legacyReadings(privateData)).toEqual([]);
  expect(legacyReadings(Object.create({ steps: 22 }))).toEqual([]);
});

it("formats recognized capture metadata and earlier aliases without exposing extra fields", () => {
  const { window_start, window_end, extractor_version } = examples.current;
  const meta = {
    window_start,
    window_end,
    extractor_version,
    source_timezone: "UTC",
    note: "private"
  };
  const feature = { ...examples.legacy, data: { meta } };
  expect(extractFeatureMetadata(feature)).toEqual({
    source: "Fitbit",
    createdAt: formatTimestamp(feature.createdAt),
    windowStart: formatTimestamp(window_start),
    windowEnd: formatTimestamp(window_end),
    extractorVersion: "diary-window-v3",
    sourceTimezone: "UTC"
  });
  expect(extractFeatureMetadata({ ...feature, extractorVersion: "v2.1" }).extractorVersion).toBe(
    "v2.1"
  );
});

it("never echoes unrecognized sources, versions, time zones or malformed dates", () => {
  const details = extractFeatureMetadata({
    ...examples.legacy,
    source: "private-provider-id",
    createdAt: NaN,
    extractorVersion: "v2.0-private",
    sourceTimezone: "private-zone",
    data: { meta: { windowStart: "private-start", windowEnd: "private-end" } }
  });
  expect(details).toEqual({
    source: "Wearable",
    createdAt: "N/A",
    extractorVersion: "N/A",
    sourceTimezone: "N/A",
    windowStart: "N/A",
    windowEnd: "N/A"
  });
});
