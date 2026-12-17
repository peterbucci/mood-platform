import type { FeatureRecord } from "../types/features";
import { formatFeatureSource } from "./featureHistoryFormatting";
import { signalGroups, type SignalReading } from "./wearableSignals";

const WEEKDAY_LABELS = [
  "Monday",
  "Tuesday",
  "Wednesday",
  "Thursday",
  "Friday",
  "Saturday",
  "Sunday"
];

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

function pickString(value: unknown): string | null {
  return typeof value === "string" && value.trim().length > 0 ? value : null;
}

const numberFormat = new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 });

export function formatReading({ definition, value }: SignalReading): string {
  if (value === null) return "N/A";
  if (typeof value === "boolean") return value ? "Yes" : "No";
  const display = numberFormat.format(value);
  switch (definition.format) {
    case "duration": {
      const minutes = Math.round(value);
      if (minutes < 60) return `${minutes} min`;
      return `${Math.floor(minutes / 60)}h ${String(minutes % 60).padStart(2, "0")}m`;
    }
    case "hour":
      if (!Number.isInteger(value) || value < 0 || value > 23) return "N/A";
      return `${value % 12 || 12}:00 ${value < 12 ? "AM" : "PM"}`;
    case "weekday":
      // The Fitbit builder uses 0 for Sunday and the demo seed uses ISO day 7.
      return WEEKDAY_LABELS[value === 0 ? 6 : value - 1] ?? "N/A";
    case "percent":
      return `${display}%`;
    case "count":
      return display;
    case "number":
      return `${display} ${definition.unit === "minutes" ? "min" : definition.unit}`;
    default:
      return "N/A";
  }
}

export function readingContext({ definition, coverage, value, source }: SignalReading) {
  if (value === null || !source) return null;
  if (definition.key === "sleep-duration") {
    const wakeTime = formatTimestamp(source.latestAt);
    return wakeTime === "N/A"
      ? "Last main sleep before check-in."
      : `Last main sleep ended ${wakeTime}.`;
  }
  if (coverage?.observedMinutes == null) return null;
  const minutes = coverage.observedMinutes;
  return `Based on ${minutes} ${minutes === 1 ? "minute" : "minutes"} of readings before check-in.`;
}

function summary(rows: SignalReading[]) {
  const measured = rows.filter((row) => row.value !== null);
  if (!measured.length) return "No reading";
  const primary = measured.find(({ definition }) =>
    ["steps", "average-hr", "sleep-duration", "resting-hr"].includes(definition.key)
  );
  if (!primary) return measured.length === 1 ? "1 reading" : `${measured.length} readings`;
  const value = formatReading(primary);
  switch (primary.definition.key) {
    case "steps":
      return `${value} ${primary.value === 1 ? "step" : "steps"}`;
    case "resting-hr":
      return `${value} resting`;
    default:
      return value;
  }
}

export function groupReadings(readings: SignalReading[]) {
  return Object.entries(signalGroups).flatMap(([group, title]) => {
    const rows = readings.filter(({ definition }) => definition.group === group);
    return rows.length ? [{ title, rows, summary: summary(rows) }] : [];
  });
}

function formatTimestampValue(value: number | string): string | null {
  const parsed = typeof value === "number" ? new Date(value * 1000) : new Date(value);
  if (Number.isNaN(parsed.getTime())) {
    return null;
  }
  return parsed.toLocaleString(undefined, {
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
    month: "short",
    year: "numeric"
  });
}

export function formatTimestamp(value: number | string | null | undefined): string {
  if (value === null || value === undefined) {
    return "N/A";
  }

  return formatTimestampValue(value) ?? "N/A";
}

function timeZoneLabel(zone: string) {
  try {
    return new Intl.DateTimeFormat(undefined, { timeZone: zone }).resolvedOptions().timeZone;
  } catch {
    return "N/A";
  }
}

export function extractFeatureMetadata(feature: FeatureRecord) {
  const meta = isRecord(feature.data.meta) ? feature.data.meta : {};

  const extractorVersion =
    pickString(feature.extractorVersion) ??
    pickString(meta.extractorVersion) ??
    pickString(meta.extractor_version) ??
    "N/A";
  const windowStart =
    pickString(feature.windowStart) ??
    pickString(meta.windowStart) ??
    pickString(meta.window_start) ??
    "N/A";
  const windowEnd =
    pickString(feature.windowEnd) ??
    pickString(meta.windowEnd) ??
    pickString(meta.window_end) ??
    "N/A";
  const sourceTimezone =
    pickString(feature.sourceTimezone) ??
    pickString(meta.sourceTimezone) ??
    pickString(meta.source_timezone) ??
    "N/A";

  return {
    source: formatFeatureSource(feature.source),
    createdAt: formatTimestamp(feature.createdAt),
    extractorVersion: /^(?:v|diary-window-v)?\d+(?:\.\d+){0,3}$/.test(extractorVersion)
      ? extractorVersion
      : "N/A",
    windowStart: formatTimestamp(windowStart),
    windowEnd: formatTimestamp(windowEnd),
    sourceTimezone: timeZoneLabel(sourceTimezone)
  };
}
