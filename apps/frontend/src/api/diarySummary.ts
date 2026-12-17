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
): Promise<SummaryEntry[]> {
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
  // Calendar arithmetic keeps the date count stable across daylight saving changes.
  const first = new Date(`${end}T00:00:00Z`);
  first.setUTCDate(first.getUTCDate() - days + 1);
  const start = first.toISOString().slice(0, 10);
  const payload = await apiGet<{
    start_date?: unknown;
    end_date?: unknown;
    time_zone?: unknown;
    rows?: unknown;
  } | null>(`/diary/summary?end_date=${end}&days=${days}&time_zone=${encodeURIComponent(zone)}`, {
    signal
  });
  if (
    payload?.start_date !== start ||
    payload.end_date !== end ||
    payload.time_zone !== zone ||
    !Array.isArray(payload.rows)
  )
    return invalid();

  const ids = new Set<string>();
  let previous = "";
  return payload.rows.map((item: unknown) => {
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
}
