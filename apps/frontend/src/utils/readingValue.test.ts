import examples from "./fixtures/wearableSignals.json";
import { formatReading, spokenReading } from "./readingValue";
import { legacyReadings, snapshotReadings } from "./wearableSignals";

function display(data: unknown) {
  const [reading] = legacyReadings(data);
  return [formatReading(reading), spokenReading(reading)];
}

it("rounds the same way across check-ins and archived readings without changing saved values", () => {
  const signals = examples.current.signals;
  const steps = 1234.56;
  const bpm = 73.25;
  const sleep = 427.75;
  const current = snapshotReadings({
    ...examples.current,
    signals: {
      steps: { ...signals.steps, value: steps },
      heart_rate: { ...signals.heart_rate, value: bpm },
      sleep: { ...signals.sleep, value: sleep }
    }
  });
  const archive = legacyReadings({ steps, avg_bpm: bpm, total_sleep_minutes: sleep });
  for (const readings of [current, archive]) {
    expect(readings.map(formatReading)).toEqual(["1,235 steps", "73.3 bpm", "7 hr 8 min"]);
    expect(readings.map(spokenReading)).toEqual([
      "1,235 steps",
      "73.3 beats per minute",
      "7 hours 8 minutes"
    ]);
    expect(readings.map(({ value }) => value)).toEqual([steps, bpm, sleep]);
  }
});

it.each([
  [0, "0 steps", "0 steps"],
  [0.25, "<1 step", "less than 1 step"],
  [0.5, "1 step", "1 step"],
  [1.2, "1 step", "1 step"],
  [1.5, "2 steps", "2 steps"],
  [null, "No reading", "No reading"]
] as const)("preserves zero and chooses step units after rounding %s", (steps, label, spoken) => {
  expect(display({ steps })).toEqual([label, spoken]);
});

it.each([
  [0.1, "<1 min", "less than 1 minute"],
  [1.1, "1 min", "1 minute"],
  [59.49, "59 min", "59 minutes"],
  [59.5, "1 hr", "1 hour"],
  [61, "1 hr 1 min", "1 hour 1 minute"],
  [419.75, "7 hr", "7 hours"]
] as const)(
  "rounds %s minutes before splitting into hours and minutes",
  (minutes, label, spoken) => {
    expect(display({ total_sleep_minutes: minutes })).toEqual([label, spoken]);
  }
);

it("applies unit precision to rolling windows and anonymous measurements", () => {
  expect(display({ derived: { stepsLast30m: 3.7 } })).toEqual(["4 steps", "4 steps"]);
  expect(display({ derived: { hrAvgLast15m: 70.01 } })).toEqual(["70 bpm", "70 beats per minute"]);
  expect(display({ signals: { extra: { value: 65.89, unit: "bpm" } } })).toEqual([
    "65.9 bpm",
    "65.9 beats per minute"
  ]);
  expect(display({ signals: { extra: { value: 7.5, unit: "minutes" } } })).toEqual([
    "7.5 min",
    "7.5 minutes"
  ]);
});

it("distinguishes a measured zero from numbers smaller than the display precision", () => {
  expect(display({ avg_bpm: 0.02 })).toEqual(["<0.1 bpm", "less than 0.1 beats per minute"]);
  expect(display({ temp: { skin_temp_deviation_c: -0 } })).toEqual(["0 °C", "0 °C"]);
  expect(display({ temp: { skin_temp_deviation_c: -0.001 } })).toEqual([
    ">-0.01 °C",
    "greater than -0.01 °C"
  ]);
});

it("speaks booleans as answers and never reads an unsupported field back as data", () => {
  expect(display({ derived: { isWeekend: true } })).toEqual(["Yes", "Yes"]);
  expect(display({ derived: { isWeekend: false } })).toEqual(["No", "No"]);
  const [unknown] = snapshotReadings({
    ...examples.current,
    signals: { unrecognized: { value: 42, unit: "internal" } }
  });
  expect(formatReading(unknown)).toBe("No reading");
  expect(spokenReading(unknown)).toBe("No reading");
});
