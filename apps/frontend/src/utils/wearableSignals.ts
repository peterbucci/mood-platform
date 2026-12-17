// A display contract, independent of extractor versions and the predictor allowlist.
export const displayVersion = "wearable-display-v1";

export const signalGroups = {
  activity: "Activity",
  heart: "Heart rate and recovery",
  sleep: "Sleep",
  day: "About the day",
  baseline: "Your usual levels",
  other: "Other readings"
} as const;

type LegacyField = string | { path: string; scale: number };
type Definition = {
  readonly key: string;
  readonly group: keyof typeof signalGroups;
  readonly label: string;
  readonly unit: string | null;
  readonly valueType: "number" | "boolean";
  readonly format: "number" | "count" | "duration" | "percent" | "hour" | "weekday" | "yesNo";
  readonly signal?: "steps" | "heart_rate" | "sleep";
  readonly signed?: boolean;
  readonly legacy: readonly LegacyField[];
};

// In a legacy feature, paths are aliases in order of preference. A day total is never
// substituted for a missing window or for an explicitly denied signal.
const numeric = { valueType: "number", format: "number" } as const;
const bpm = { ...numeric, unit: "bpm" };
const minutes = { ...numeric, unit: "minutes" };
const kcal = { ...numeric, unit: "kcal" };
const percent = { ...numeric, unit: "%", format: "percent" } as const;
const flag = { valueType: "boolean", unit: null, format: "yesNo" } as const;
const ms = { ...numeric, unit: "ms" };
const grams = { ...numeric, unit: "g" };
const stepCount = { ...numeric, unit: "steps", format: "count" } as const;

function historical(
  key: string,
  group: Definition["group"],
  label: string,
  presentation: Pick<Definition, "unit" | "valueType" | "format" | "signed">,
  ...legacy: LegacyField[]
): Definition {
  return { key, group, label, ...presentation, legacy };
}

export const signalDefinitions: readonly Definition[] = [
  {
    key: "steps",
    signal: "steps",
    group: "activity",
    label: "Steps",
    ...stepCount,
    legacy: [
      "activity.steps_count",
      "activity.step_count",
      "activity.steps",
      "activity.stepsCount",
      "steps.count",
      "steps.steps_count",
      "steps_count",
      "steps"
    ]
  },
  {
    key: "average-hr",
    signal: "heart_rate",
    group: "heart",
    label: "Average heart rate",
    ...bpm,
    legacy: ["heart_rate.avg_bpm", "heart_rate.average_bpm", "heart_rate.avgBpm", "avg_bpm"]
  },
  {
    key: "sleep-duration",
    signal: "sleep",
    group: "sleep",
    label: "Sleep duration",
    ...minutes,
    format: "duration",
    legacy: [
      "sleep.total_sleep_minutes",
      "sleep.minutes_asleep",
      "sleep.totalSleepMinutes",
      "total_sleep_minutes",
      { path: "derived.sleepDurationLastNightHrs", scale: 60 }
    ]
  },
  {
    key: "resting-hr",
    group: "heart",
    label: "Resting heart rate",
    ...bpm,
    legacy: [
      "heart_rate.resting_hr",
      "resting_hr.resting_hr",
      "resting_hr_features.resting_hr",
      "derived.resting_hr",
      "resting_heart_rate.bpm",
      "resting_heart_rate.resting_bpm",
      "derived.restingHR",
      "resting_hr"
    ]
  },
  {
    key: "active-minutes",
    group: "activity",
    label: "Active minutes",
    ...minutes,
    legacy: [
      "activity.active_zone_minutes",
      "activity.active_minutes",
      "activity.activeZoneMinutes",
      "activity.activeMinutes",
      "exercise.active_minutes",
      "derived.azmToday",
      "active_zone_minutes"
    ]
  },
  {
    key: "calories-burned",
    group: "activity",
    label: "Calories burned",
    ...kcal,
    legacy: [
      "activity.calories_out_kcal",
      "activity.calories_burned_kcal",
      "calories.burned_kcal",
      "calories.calories_burned_kcal",
      "derived.caloriesOutToday",
      "calories_out_kcal",
      "burned_kcal"
    ]
  },
  {
    key: "sleep-efficiency",
    group: "sleep",
    label: "Sleep efficiency",
    ...percent,
    legacy: [
      "sleep.sleep_efficiency_pct",
      "sleep.sleep_efficiency",
      "sleep.sleepEfficiencyPct",
      "derived.sleepEfficiency",
      "sleep_efficiency_pct",
      "sleep_efficiency"
    ]
  },
  historical(
    "hrv",
    "heart",
    "Heart rate variability",
    ms,
    "hrv.daily_rmssd",
    "derived.hrvRmssdDaily",
    "daily_rmssd"
  ),
  historical(
    "deep-hrv",
    "heart",
    "Heart rate variability in deep sleep",
    ms,
    "hrv.deep_rmssd",
    "derived.hrvDeepRmssdDaily"
  ),
  historical("distance", "activity", "Distance", { ...numeric, unit: "km" }, "steps.distance_km"),
  historical(
    "floors",
    "activity",
    "Floors climbed",
    { ...numeric, unit: "floors", format: "count" },
    "steps.floors_climbed"
  ),
  historical(
    "workouts",
    "activity",
    "Workouts",
    { ...numeric, unit: "workouts", format: "count" },
    "exercise.workout_count"
  ),
  historical("vigorous", "activity", "Vigorous activity", minutes, "exercise.vigorous_minutes"),
  historical("lowest-hr", "heart", "Lowest heart rate", bpm, "heart_rate.min_bpm"),
  historical("highest-hr", "heart", "Highest heart rate", bpm, "heart_rate.max_bpm"),
  historical(
    "deep-sleep",
    "sleep",
    "Deep sleep",
    { ...minutes, format: "duration" },
    "sleep.deep_sleep_minutes"
  ),
  historical("awake", "sleep", "Time awake", minutes, "derived.wasoMinutes"),
  historical(
    "breathing",
    "sleep",
    "Breathing during sleep",
    { ...numeric, unit: "breaths/min" },
    "breathing_rate.sleeping_br"
  ),
  historical("oxygen", "heart", "Average blood oxygen", percent, "spo2.avg_spo2"),
  historical("min-oxygen", "heart", "Lowest blood oxygen", percent, "spo2.min_spo2"),
  historical("max-oxygen", "heart", "Highest blood oxygen", percent, "spo2.max_spo2"),
  historical(
    "calories-in",
    "day",
    "Calories consumed",
    kcal,
    "calories.consumed_kcal",
    "calories.calories_consumed_kcal",
    "nutrition.calories_in_kcal"
  ),
  historical(
    "net-calories",
    "day",
    "Net calories",
    { ...kcal, signed: true },
    "calories.net_kcal",
    "calories.net_calories_kcal"
  ),
  historical("water", "day", "Water", { ...numeric, unit: "mL" }, "water.water_ml"),
  historical("carbs", "day", "Carbohydrates", grams, "nutrition.carbs_g"),
  historical("protein", "day", "Protein", grams, "nutrition.protein_g"),
  historical("fat", "day", "Fat", grams, "nutrition.fat_g"),
  historical("weekday", "day", "Weekday", flag, "derived.weekday_flag", "weekday_flag"),
  historical(
    "weekend",
    "day",
    "Weekend",
    flag,
    "derived.is_weekend",
    "derived.isWeekend",
    "is_weekend"
  ),
  historical(
    "day-of-week",
    "day",
    "Day of week",
    { ...numeric, unit: null, format: "weekday" },
    "derived.day_of_week",
    "derived.dayOfWeek",
    "day_of_week"
  ),
  historical(
    "hour",
    "day",
    "Hour of day",
    { ...numeric, unit: "hours", format: "hour" },
    "derived.hour_of_day",
    "derived.hourOfDay",
    "hour_of_day"
  ),
  historical(
    "resting-hr-change",
    "baseline",
    "Resting heart rate change",
    { ...bpm, signed: true },
    "resting_heart_rate.baseline_shift_bpm"
  ),
  historical(
    "usual-hrv",
    "baseline",
    "Usual heart rate variability",
    ms,
    "personal_baseline.hrv_mean",
    "derived.hrvRmssd7dAvg"
  ),
  historical("usual-hr", "baseline", "Usual resting heart rate", bpm, "derived.rhrMean7d"),
  historical(
    "skin-temp-change",
    "baseline",
    "Skin temperature change",
    { ...numeric, unit: "°C", signed: true },
    "temp.skin_temp_deviation_c"
  ),
  // Keep shorter windows distinct from one another and from daily totals.
  historical("latest-hr", "heart", "Latest heart rate", bpm, "derived.hrNow"),
  historical(
    "min-hr-15m",
    "heart",
    "Lowest heart rate over 15 minutes",
    bpm,
    "derived.hrMinLast15m"
  ),
  historical(
    "max-hr-15m",
    "heart",
    "Highest heart rate over 15 minutes",
    bpm,
    "derived.hrMaxLast15m"
  ),
  ...[5, 15, 60].map((n) =>
    historical(
      `hr-${n}m`,
      "heart",
      `Average heart rate over ${n} minutes`,
      bpm,
      `derived.hrAvgLast${n}m`
    )
  ),
  ...[5, 15, 30, 60].map((n) =>
    historical(
      `steps-${n}m`,
      "activity",
      `Steps over ${n} minutes`,
      stepCount,
      `derived.stepsLast${n}m`
    )
  ),
  historical("steps-3h", "activity", "Steps over 3 hours", stepCount, "derived.stepsLast3h")
];

export const unknownSignal = {
  key: "unknown",
  group: "other",
  label: "Other reading",
  unit: null,
  valueType: "unknown",
  format: "unsupported"
} as const;

export type SignalDefinition = Definition | typeof unknownSignal;
export function definitionForSignal(key: string): SignalDefinition {
  return signalDefinitions.find((item) => item.signal === key) ?? unknownSignal;
}

const reasons = [
  "absent",
  "gap",
  "denied",
  "unsupported",
  "malformed",
  "stale",
  "unsupported_interval",
  "conflicting_samples",
  "insufficient_coverage"
] as const;
type MissingReason = (typeof reasons)[number];

const watchStates = [
  "ready",
  "waiting",
  "disabled",
  "denied",
  "unsupported",
  "temporary_error",
  "reconnect_required",
  "expired",
  "disconnected"
] as const;

export type WatchState = (typeof watchStates)[number];

export type SignalReading = {
  definition: SignalDefinition;
  value: number | boolean | null;
  missingReason: MissingReason | null;
  watch?: { state: WatchState; receivedLater: boolean };
  coverage: { fraction: number | null; observedMinutes: number | null } | null;
  source: { name: string | null; latestAt: string | null; availableAt: string | null } | null;
};

function field(object: unknown, key: string): unknown {
  if (!object || typeof object !== "object" || Array.isArray(object)) return;
  if (Object.prototype.hasOwnProperty.call(object, key))
    return (object as Record<string, unknown>)[key];
}

function text(value: unknown) {
  return typeof value === "string" && value.trim() ? value : null;
}

function fraction(value: unknown) {
  return typeof value === "number" && value >= 0 && value <= 1 ? value : null;
}

function readSignal(definition: SignalDefinition, raw: unknown): SignalReading {
  if (definition.valueType === "unknown") {
    return { definition, value: null, missingReason: "unsupported", coverage: null, source: null };
  }
  const value = field(raw, "value");
  const reason = field(raw, "missing_reason");
  const observed = field(raw, "observed_minutes");
  let missingReason =
    reason == null ? null : (reasons.find((item) => item === reason) ?? "unsupported");
  if (field(raw, "unit") !== definition.unit) missingReason = "malformed";
  // A measured value can be too old or too sparse for analysis. Keep both facts.
  const measured =
    typeof value === "number" &&
    Number.isFinite(value) &&
    value >= 0 &&
    observed !== 0 &&
    field(raw, "coverage") !== 0 &&
    (definition.signal !== "sleep" || value > 0) &&
    (missingReason === null ||
      missingReason === "stale" ||
      missingReason === "insufficient_coverage");
  return {
    definition,
    value: measured ? value : null,
    missingReason: measured
      ? missingReason
      : (missingReason ?? (value == null ? "absent" : "malformed")),
    coverage: {
      fraction: fraction(field(raw, "coverage")),
      observedMinutes:
        typeof observed === "number" && Number.isInteger(observed) && observed >= 0
          ? observed
          : null
    },
    source: {
      name: text(field(raw, "source")),
      latestAt: text(field(raw, "latest_at")),
      availableAt: text(field(raw, "available_at"))
    }
  };
}

const knownFields = new Set(
  signalDefinitions.flatMap(({ key, signal, legacy }) => [
    key,
    signal,
    ...legacy.map((alias) => (typeof alias === "string" ? alias : alias.path).split(".").pop())
  ])
);
const displayUnits = new Set(signalDefinitions.map(({ unit }) => unit));
const privateField =
  /private|note|meta|diagnostic|raw|payload|source|provider|device|user|owner|token|auth|credential|password|account|serial|secret|key|location|context|rating|question|answer|mood|pleasantness|activation|energy|stress|predictor|id$/i;

// Only accept additional measurements inside the dedicated signals container.
// Never carry their names, provider details or arbitrary text into the display model.
function otherReadings(signals: object, reportUnsupported: boolean): SignalReading[] {
  const readings: SignalReading[] = [];
  let unsupported = false;
  for (const key of Object.keys(signals).sort()) {
    if (knownFields.has(key)) continue;
    const raw = field(signals, key);
    const unit = field(raw, "unit");
    if (
      !/^[a-z][a-z0-9_-]*$/i.test(key) ||
      privateField.test(key) ||
      typeof unit !== "string" ||
      !displayUnits.has(unit)
    ) {
      unsupported = true;
      continue;
    }
    const number = readings.length + 1;
    const definition = historical(
      `other-${number}`,
      "other",
      `Other reading ${number}`,
      unit === "%" ? percent : { ...numeric, unit }
    );
    const reading = readSignal(definition, raw);
    if (typeof reading.value !== "number" || (unit === "%" && reading.value > 100)) {
      unsupported = true;
      continue;
    }
    readings.push({ ...reading, source: null, coverage: null });
  }
  if (unsupported && reportUnsupported) readings.push(readSignal(unknownSignal, null));
  return readings;
}

// Read summaries only. Never traverse predictors, labels, notes or the raw provider response.
export function snapshotReadings(snapshot: unknown): SignalReading[] {
  const version = field(snapshot, "extractor_version");
  if (
    version !== "diary-window-v1" &&
    version !== "diary-window-v2" &&
    version !== "diary-window-v3"
  )
    return [];
  const pending = field(snapshot, "status") === "pending";
  const signals = pending ? null : field(snapshot, "signals");
  const statuses = field(snapshot, "watch_status");
  const readings = signalDefinitions.flatMap((definition): SignalReading[] => {
    if (!definition.signal) return [];
    const raw = field(signals, definition.signal);
    const status = field(statuses, definition.signal);
    const state = watchStates.find((known) => known === field(status, "state"));
    const receivedLater = field(status, "received_later");
    if (!state || typeof receivedLater !== "boolean") {
      return raw === undefined ? [] : [readSignal(definition, raw)];
    }
    // A pending check-in can have a permission or delivery state before any values exist.
    const reading: SignalReading =
      raw === undefined
        ? { definition, value: null, missingReason: null, coverage: null, source: null }
        : readSignal(definition, raw);
    return [
      { ...reading, watch: { state, receivedLater: receivedLater && reading.value !== null } }
    ];
  });
  if (!signals || typeof signals !== "object" || Array.isArray(signals)) return readings;
  return readings.concat(otherReadings(signals, true));
}

function legacyValue(raw: unknown, definition: Definition, scale: number) {
  if (definition.valueType === "boolean") return typeof raw === "boolean" ? raw : null;
  // Older archives include decimal strings. Empty strings and booleans are not zeroes.
  const value = typeof raw === "string" && /^-?\d+(?:\.\d+)?$/.test(raw.trim()) ? Number(raw) : raw;
  if (typeof value !== "number" || !Number.isFinite(value * scale)) return null;
  if (value < 0 && !definition.signed) return null;
  if (definition.format === "percent" && value > 100) return null;
  if (definition.format === "hour" && (!Number.isInteger(value) || value > 23)) return null;
  if (definition.format === "weekday" && (!Number.isInteger(value) || value > 7)) return null;
  return value * scale;
}

export function legacyReadings(data: unknown): SignalReading[] {
  const readings: SignalReading[] = [];
  for (const definition of signalDefinitions) {
    let found = false;
    let value: SignalReading["value"] = null;
    for (const alias of definition.legacy) {
      const { path, scale } = typeof alias === "string" ? { path: alias, scale: 1 } : alias;
      const raw = path.split(".").reduce<unknown>(field, data);
      if (raw === undefined || (raw !== null && typeof raw === "object")) continue;
      found = true;
      value = legacyValue(raw, definition, scale);
      if (value !== null) break;
    }
    if (!found) continue;
    readings.push({
      definition,
      value,
      missingReason: value === null ? "absent" : null,
      coverage:
        definition.key === "hrv"
          ? { fraction: fraction(field(field(data, "hrv"), "coverage")), observedMinutes: null }
          : null,
      source: null
    });
  }
  const signals = field(data, "signals");
  if (signals && typeof signals === "object" && !Array.isArray(signals))
    readings.push(...otherReadings(signals, false));
  return readings;
}
