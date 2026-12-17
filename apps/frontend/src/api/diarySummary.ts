import type { DiaryEntry, Dimension, Rating } from "../types/diary";
import { apiGet } from "./client";
import { createApiError } from "./errors";

export type SummaryDays = 7 | 14 | 30;
export type SummaryEntry = Pick<
  DiaryEntry,
  | "id"
  | "observed_at"
  | "revision"
  | "schema_version"
  | "questionnaire_version"
  | "source"
  | Dimension
  | "label_category_key"
  | "label_emotion"
> & { local_date: string };

type SummaryPeriod = { start_date: string; end_date: string; time_zone: string };
export type DiarySummary = SummaryPeriod & { rows: SummaryEntry[] };
export type WatchCoverage = SummaryPeriod & {
  total: number;
  steps: number;
  heart_rate: number;
  sleep: number;
  pending: number;
};

function rangeQuery(end: string, days: SummaryDays, zone: string) {
  return `end_date=${encodeURIComponent(end)}&days=${days}&time_zone=${encodeURIComponent(zone)}`;
}

function firstDate(end: string, days: SummaryDays) {
  // Calendar arithmetic keeps the date count stable across daylight saving changes.
  const first = new Date(`${end}T00:00:00Z`);
  first.setUTCDate(first.getUTCDate() - days + 1);
  return first.toISOString().slice(0, 10);
}

function invalid(): never {
  throw createApiError({ message: "Invalid diary summary." });
}

function rating(value: unknown): value is Rating | null {
  return (
    value === null ||
    (typeof value === "number" && Number.isInteger(value) && value >= 1 && value <= 7)
  );
}

function parseEntry(value: unknown): SummaryEntry {
  if (!value || typeof value !== "object" || Array.isArray(value)) return invalid();
  const {
    id,
    observed_at,
    local_date,
    revision,
    schema_version,
    questionnaire_version,
    source,
    pleasantness,
    activation,
    energy,
    stress,
    label_category_key,
    label_emotion
  } = value as Record<string, unknown>;
  if (
    typeof id !== "string" ||
    !id.trim() ||
    typeof observed_at !== "string" ||
    typeof local_date !== "string" ||
    typeof revision !== "number" ||
    !Number.isSafeInteger(revision) ||
    revision < 1 ||
    !rating(pleasantness) ||
    !rating(activation) ||
    !rating(energy) ||
    !rating(stress)
  )
    return invalid();

  if (schema_version === 0) {
    if (
      source !== "legacy" ||
      questionnaire_version !== null ||
      typeof label_category_key !== "string" ||
      typeof label_emotion !== "string" ||
      [pleasantness, activation, energy, stress].some((answer) => answer !== null)
    )
      return invalid();
  } else if (
    schema_version !== 1 ||
    typeof questionnaire_version !== "string" ||
    !questionnaire_version.trim() ||
    (source !== "prompt" && source !== "personal" && source !== "retrospective") ||
    label_category_key !== null ||
    label_emotion !== null
  )
    return invalid();

  return {
    id,
    observed_at,
    local_date,
    revision,
    schema_version,
    questionnaire_version,
    source,
    pleasantness,
    activation,
    energy,
    stress,
    label_category_key,
    label_emotion
  };
}

export async function getDiarySummary(
  days: SummaryDays,
  signal: AbortSignal
): Promise<DiarySummary> {
  const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
  const calendar = new Intl.DateTimeFormat("en-US", {
    timeZone: zone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit"
  });
  function localDay(instant: Date) {
    const parts = calendar.formatToParts(instant);
    const part = (key: string) => parts.find(({ type }) => type === key)?.value;
    return `${part("year")}-${part("month")}-${part("day")}`;
  }
  const end = localDay(new Date());
  const start = firstDate(end, days);
  const payload = await apiGet<Record<string, unknown> | null>(
    `/diary/summary?${rangeQuery(end, days, zone)}`,
    { signal }
  );
  if (
    payload?.start_date !== start ||
    payload.end_date !== end ||
    payload.time_zone !== zone ||
    !Array.isArray(payload.rows)
  )
    return invalid();

  const ids = new Set<string>();
  let previous = "";
  const rows = payload.rows.map((item: unknown) => {
    const row = parseEntry(item);
    // Keep PostgreSQL microseconds when checking chronological order, even on millisecond clocks.
    const stamp = /^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.(\d{1,6}))?(?:Z|\+00:00)$/.exec(
      row.observed_at
    );
    if (!stamp) return invalid();
    const instant = new Date(stamp[1] + "Z");
    const order = stamp[1] + (stamp[2] ?? "").padEnd(6, "0");
    if (
      !Number.isFinite(instant.getTime()) ||
      instant.toISOString().slice(0, 19) !== stamp[1] ||
      row.local_date < start ||
      row.local_date > end ||
      row.local_date !== localDay(instant) ||
      ids.has(row.id) ||
      order < previous
    )
      return invalid();
    ids.add(row.id);
    previous = order;
    return row;
  });
  return { start_date: start, end_date: end, time_zone: zone, rows };
}

function count(value: unknown, limit = Number.MAX_SAFE_INTEGER): value is number {
  return typeof value === "number" && Number.isSafeInteger(value) && value >= 0 && value <= limit;
}

export async function getWatchCoverage(
  summary: SummaryPeriod,
  days: SummaryDays,
  signal: AbortSignal
): Promise<WatchCoverage> {
  // The user can open this after midnight or after switching device time zones.
  const { start_date, end_date, time_zone } = summary;
  if (firstDate(end_date, days) !== start_date) return invalid();
  const payload = await apiGet<Record<string, unknown> | null>(
    `/diary/watch-coverage?${rangeQuery(end_date, days, time_zone)}`,
    { signal }
  );
  if (
    payload?.start_date !== start_date ||
    payload.end_date !== end_date ||
    payload.time_zone !== time_zone
  )
    return invalid();

  const { total, pending, steps, heart_rate, sleep } = payload;
  if (!count(total) || !count(pending, total)) return invalid();
  const settled = total - pending;
  if (!count(steps, settled) || !count(heart_rate, settled) || !count(sleep, settled))
    return invalid();
  return { start_date, end_date, time_zone, total, pending, steps, heart_rate, sleep };
}
