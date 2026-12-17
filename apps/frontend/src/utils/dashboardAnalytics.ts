import type { DiarySummary, SummaryEntry } from "../api/diarySummary";
import type { Dimension } from "../types/diary";
import { checkInTime } from "./diaryFormatting";
import { formatMoodCategory } from "./moodFormatting";
import { currentQuestionnaire } from "./questionnaire";

const questionnaire = currentQuestionnaire();
export type CoverageDay = { date: string; status: "rated" | "skipped" | "empty" };

export function usesCurrentQuestions(row: SummaryEntry) {
  return row.schema_version === 1 && row.questionnaire_version === questionnaire.version;
}

export function describeRating(entry: SummaryEntry, key: Dimension) {
  const date = new Date(entry.observed_at).toLocaleDateString(undefined, {
    month: "short",
    day: "numeric",
    year: "numeric"
  });
  const value = entry[key];
  return `${date}, ${checkInTime(entry.observed_at)} · ${value === null ? "Skipped" : value + " of 7"}`;
}

// These are calendar labels already in the requested zone. UTC arithmetic on the
// labels prevents a second zone conversion and handles short and long local days.
function calendarDate(day: string) {
  return new Date(day + "T00:00:00Z");
}

const dateOptions = { timeZone: "UTC", month: "short", day: "numeric" } as const;
const shortDate = new Intl.DateTimeFormat("en-US", dateOptions);
const fullDate = new Intl.DateTimeFormat("en-US", { ...dateOptions, year: "numeric" });

export function dateSpan(first: string, last: string) {
  const format = first.slice(0, 4) === last.slice(0, 4) ? shortDate : fullDate;
  const start = format.format(calendarDate(first));
  if (first === last) return start;
  const end =
    first.slice(0, 7) === last.slice(0, 7)
      ? Number(last.slice(-2))
      : format.format(calendarDate(last));
  return `${start}–${end}`;
}

export function diaryCoverage(summary: DiarySummary) {
  const current = summary.rows.filter(usesCurrentQuestions);
  const categories = new Map<string, number>();
  for (const row of summary.rows) {
    if (row.schema_version !== 0) continue;
    const category = formatMoodCategory(row.label_category_key);
    categories.set(category, (categories.get(category) ?? 0) + 1);
  }
  const dates: string[] = [];
  const end = calendarDate(summary.end_date);
  const date = calendarDate(summary.start_date);
  while (date <= end) {
    dates.push(date.toISOString().slice(0, 10));
    date.setUTCDate(date.getUTCDate() + 1);
  }
  const active = new Set(current.map((entry) => entry.local_date));
  const questions = questionnaire.questions.map((item) => {
    const answers = current.filter((entry) => entry[item.key] !== null);
    const rated = new Set(answers.map((entry) => entry.local_date));
    const days = dates.map(
      (date): CoverageDay => ({
        date,
        status: rated.has(date) ? "rated" : active.has(date) ? "skipped" : "empty"
      })
    );
    return { ...item, count: answers.length, latest: answers[answers.length - 1], days };
  });
  return {
    current,
    questions,
    categories: Array.from(categories),
    period: dateSpan(summary.start_date, summary.end_date),
    activeDays: active.size,
    totalDays: dates.length
  };
}
