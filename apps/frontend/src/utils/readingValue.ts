import type { SignalReading, WatchState } from "./wearableSignals";

const watchLabels: Record<Exclude<WatchState, "ready">, string> = {
  waiting: "Waiting for watch data",
  disabled: "Watch sync is off",
  denied: "No permission",
  unsupported: "Not supported",
  temporary_error: "Watch sync delayed",
  reconnect_required: "Reconnect Google Health",
  disconnected: "Watch disconnected",
  expired: "No reading after 24 hours"
};

export function watchLabel({ watch, value }: SignalReading) {
  if (!watch) return undefined;
  if (watch.state === "expired" && value !== null) return "Partial reading";
  return watch.state === "ready" ? undefined : watchLabels[watch.state];
}

const weekdays = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
const whole = new Intl.NumberFormat(undefined, { maximumFractionDigits: 0 });
const tenths = new Intl.NumberFormat(undefined, { maximumFractionDigits: 1 });
const hundredths = new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 });

function quantity(value: number, unit: string) {
  return `${whole.format(value)} ${unit}${value === 1 ? "" : "s"}`;
}

function stepCount(value: number) {
  return value > 0 && value < 0.5 ? "<1" : whole.format(value || 0);
}

function duration(value: number, spoken: boolean) {
  // Round the total once, so a partial minute can carry into the next hour.
  const total = Math.round(value || 0);
  if (value > 0 && total === 0) return spoken ? "less than 1 minute" : "<1 min";
  const hours = Math.floor(total / 60);
  const minutes = total % 60;
  const parts = [];
  if (hours) parts.push(spoken ? quantity(hours, "hour") : `${whole.format(hours)} hr`);
  if (minutes || !hours)
    parts.push(spoken ? quantity(minutes, "minute") : `${whole.format(minutes)} min`);
  return parts.join(" ");
}

function numberText(value: number, spoken: boolean, precision: 0.01 | 0.1 = 0.01) {
  // A value below the display precision is still different from a recorded zero.
  const format = precision === 0.1 ? tenths : hundredths;
  if (value === 0) return format.format(0);
  if (Math.abs(value) >= precision / 2) return format.format(value);
  if (value < 0) return (spoken ? "greater than " : ">") + format.format(-precision);
  return (spoken ? "less than " : "<") + format.format(precision);
}

function render(reading: SignalReading, spoken: boolean): string {
  const { definition, value } = reading;
  if (value === null || definition.format === "unsupported")
    return watchLabel(reading) ?? "No reading";
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (!Number.isFinite(value)) return "No reading";
  if (definition.unit === "steps") {
    const count = stepCount(value);
    if (count === "<1") return spoken ? "less than 1 step" : "<1 step";
    return `${count} ${Math.round(value) === 1 ? "step" : "steps"}`;
  }
  switch (definition.format) {
    case "duration":
      return duration(value, spoken);
    case "hour":
      if (!Number.isInteger(value) || value < 0 || value > 23) return "No reading";
      return `${value % 12 || 12}:00 ${value < 12 ? "AM" : "PM"}`;
    case "weekday":
      // The Fitbit builder uses 0 for Sunday and the demo seed uses ISO day 7.
      return weekdays[value === 7 ? 0 : value] ?? "No reading";
    case "percent":
      return numberText(value, spoken) + (spoken ? " percent" : "%");
    case "count":
      return numberText(value, spoken);
    case "number": {
      const unit = definition.unit;
      if (unit === "bpm") {
        const rate = numberText(value, spoken, 0.1);
        return `${rate} ${spoken ? "beats per minute" : "bpm"}`;
      }
      const number = numberText(value, spoken);
      if (unit === "minutes" && !spoken) return `${number} min`;
      if (unit === "minutes" && number === whole.format(1)) return `${number} minute`;
      return `${number} ${unit}`;
    }
    default:
      return "No reading";
  }
}

// The primary count already has a "Steps" label. Keep the full unit in summaries and speech.
export function readingRow(reading: SignalReading) {
  const {
    definition: { label, key },
    value
  } = reading;
  const count = key === "steps" && typeof value === "number" && Number.isFinite(value);
  return {
    label,
    value: count ? stepCount(value) : formatReading(reading),
    spokenLabel: count ? spokenReading(reading) : `${label}, ${spokenReading(reading)}`
  };
}

export function formatReading(reading: SignalReading) {
  return render(reading, false);
}

export function spokenReading(reading: SignalReading) {
  return render(reading, true);
}
