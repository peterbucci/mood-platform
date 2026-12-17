import type { FeatureRecord } from "../types/features";
import { formatFeatureSource } from "./featureHistoryFormatting";
import { formatReading, spokenReading, watchLabel } from "./readingValue";
import { signalGroups, type SignalReading, type WatchState } from "./wearableSignals";

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

function pickString(value: unknown): string | null {
  return typeof value === "string" && value.trim().length > 0 ? value : null;
}

const explanations: Record<NonNullable<SignalReading["missingReason"]>, string> = {
  absent: "No reading was available.",
  denied: "Permission to read this data wasn’t granted.",
  unsupported: "This reading isn’t supported.",
  gap: "No readings were available for this period.",
  malformed: "The saved reading couldn’t be used.",
  stale: "The latest reading was already out of date at check-in.",
  unsupported_interval: "The reading covers a different time period.",
  conflicting_samples: "The saved readings disagreed.",
  insufficient_coverage: "Too few minutes were recorded to represent the whole period."
};

const watchDetails: Partial<Record<WatchState, string>> = {
  waiting: "Your check-in is saved. Readings from before check-in can arrive up to 24 hours later.",
  disabled: "Automatic sync was off for this check-in.",
  denied: "The diary can’t request this reading without permission.",
  unsupported: "Google Health can’t provide this reading.",
  temporary_error: "Your check-in is saved. We’ll check again automatically.",
  reconnect_required: "Open Watch connection in Settings to reconnect.",
  disconnected: "This check-in won’t request more readings.",
  expired: "The 24-hour wait for this check-in has ended."
};

export function windowLengthMinutes(start: string | null, end: string | null) {
  if (!start || !end) return undefined;
  const minutes = (Date.parse(end) - Date.parse(start)) / 60000;
  return Number.isInteger(minutes) && minutes > 0 ? minutes : undefined;
}

// Only steps and heart rate use the minute window. Sleep coverage marks a completed session.
export function readingCoverage(reading: SignalReading, windowMinutes?: number) {
  const { coverage, value, definition } = reading;
  if (value === null) return watchLabel(reading) ?? "No reading";
  if (definition.key === "sleep-duration" && reading.source) return "Main sleep recorded";
  if (!coverage) return null;
  const { observedMinutes, fraction } = coverage;
  if (observedMinutes !== null) {
    if (windowMinutes && observedMinutes <= windowMinutes) {
      return `${observedMinutes} of ${windowMinutes} minutes`;
    }
    return `${observedMinutes} ${observedMinutes === 1 ? "minute" : "minutes"}`;
  }
  if (fraction === null) return null;
  const percent = Math.round(fraction * 100);
  if (percent === 100 && fraction < 1) return "Over 99%";
  if (percent === 0 && fraction > 0) return "Under 1%";
  return `${percent}%`;
}

function measurementContext(reading: SignalReading, windowMinutes?: number) {
  const { value, source, definition, missingReason } = reading;
  const reason =
    reading.watch && missingReason === "stale"
      ? "The last reading was more than 5 minutes old when you started this check-in."
      : missingReason && explanations[missingReason];
  if (value === null) return missingReason === "absent" ? null : reason;
  if (definition.key === "sleep-duration" && source) {
    const wakeTime = formatTimestamp(source.latestAt);
    return wakeTime === "N/A"
      ? "Last main sleep before check-in."
      : `Last main sleep ended ${wakeTime}.`;
  }
  const coverage = readingCoverage(reading, windowMinutes);
  if (!coverage) return reason;
  if (reading.coverage?.observedMinutes == null)
    return [`Readings cover ${coverage.toLowerCase()} of this period.`, reason]
      .filter(Boolean)
      .join(" ");
  const recorded = definition.key === "average-hr" ? "Average based on" : "Recorded for";
  const missing = windowMinutes ? windowMinutes - reading.coverage.observedMinutes : 0;
  const gap =
    missing > 0 && definition.key === "steps"
      ? `Activity in the other ${missing === 1 ? "minute" : `${missing} minutes`} is unknown.`
      : null;
  return [`${recorded} ${coverage}.`, reason ?? gap].filter(Boolean).join(" ");
}

export function readingContext(reading: SignalReading, windowMinutes?: number) {
  if (!reading.watch) return measurementContext(reading, windowMinutes);
  const label = watchLabel(reading);
  const measured = reading.value !== null;
  return (
    [
      measured && label ? `${label}.` : null,
      reading.watch.receivedLater && "Received after check-in.",
      watchDetails[reading.watch.state],
      measured || !label ? measurementContext(reading, windowMinutes) : null
    ]
      .filter(Boolean)
      .join(" ") || null
  );
}

function summaryNote(primary: SignalReading, windowMinutes?: number) {
  const { coverage, missingReason } = primary;
  if (missingReason === "stale") return "Out of date";
  if (missingReason === "insufficient_coverage") return "Limited data";
  if (!coverage) return undefined;
  const partial =
    (coverage.fraction != null && coverage.fraction < 1) ||
    (windowMinutes && coverage.observedMinutes != null && coverage.observedMinutes < windowMinutes);
  return partial ? (readingCoverage(primary, windowMinutes) ?? "Partial") : undefined;
}

function summary(rows: SignalReading[], windowMinutes?: number) {
  const measured = rows.filter((row) => row.value !== null);
  if (!measured.length) {
    const label = rows.length === 1 && watchLabel(rows[0]);
    if (label) return { summary: label };
    const reason = rows.length === 1 ? rows[0].missingReason : null;
    if (reason === "denied") return { summary: "No permission" };
    if (reason === "unsupported") return { summary: "Not supported" };
    if (reason === "stale") return { summary: "Out of date" };
    return { summary: "No reading" };
  }
  const primary =
    measured.find(({ definition }) =>
      ["steps", "average-hr", "sleep-duration"].includes(definition.key)
    ) ?? measured.find(({ definition }) => definition.key === "resting-hr");
  if (!primary)
    return { summary: measured.length === 1 ? "1 reading" : `${measured.length} readings` };

  const resting = primary.definition.key === "resting-hr" ? " resting" : "";
  const note =
    [
      watchLabel(primary) ?? summaryNote(primary, windowMinutes),
      primary.watch?.receivedLater && "Received after check-in"
    ]
      .filter(Boolean)
      .join(" · ") || undefined;
  return {
    summary: formatReading(primary) + resting,
    note,
    spokenSummary: [
      spokenReading(primary) + resting,
      note && readingContext(primary, windowMinutes)
    ]
      .filter(Boolean)
      .join(". ")
  };
}

export function groupReadings(readings: SignalReading[], windowMinutes?: number) {
  return Object.entries(signalGroups).flatMap(([group, title]) => {
    const rows = readings.filter(({ definition }) => definition.group === group);
    return rows.length ? [{ title, rows, ...summary(rows, windowMinutes) }] : [];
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
