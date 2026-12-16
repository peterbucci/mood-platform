import type { FeatureData, FeatureRecord } from "../types/features";
import { formatFeatureSource } from "./featureHistoryFormatting";
import { legacyReadings, signalGroups, type SignalReading } from "./wearableSignals";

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

const highlights = ["steps", "sleep-duration", "resting-hr", "average-hr"];

export function featureReadings(data: FeatureData) {
  const readings = legacyReadings(data).map((reading) => ({
    key: reading.definition.key,
    label: reading.definition.label,
    group: reading.definition.group,
    value: formatReading(reading)
  }));
  const metrics = readings.filter(({ key, value }) => highlights.includes(key) && value !== "N/A");
  const sections = Object.entries(signalGroups)
    .map(([group, title]) => ({
      title,
      rows: readings.filter((row) => row.group === group)
    }))
    .filter(({ rows }) => rows.length > 0);
  return { metrics, sections };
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

  const formatted = formatTimestampValue(value);
  if (formatted) {
    return formatted;
  }

  return String(value);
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
    extractorVersion,
    windowStart: formatTimestamp(windowStart),
    windowEnd: formatTimestamp(windowEnd),
    sourceTimezone
  };
}
