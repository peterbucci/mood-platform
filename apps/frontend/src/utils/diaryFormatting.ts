import type { DiaryEntry } from "../types/diary";
import { questionnaireFor } from "./questionnaire";

export function checkInType(entry: Pick<DiaryEntry, "schema_version" | "source">) {
  if (entry.schema_version === 0) return "Legacy entry";
  if (entry.source === "prompt") return "Reminder check-in";
  if (entry.source === "retrospective") return "Looking back";
  return entry.source === "personal" ? "Personal check-in" : "Check-in";
}

export function entryTitle(entry: DiaryEntry, compact = false) {
  if (entry.schema_version === 0) {
    return (
      [entry.label_category_key, entry.label_emotion].filter(Boolean).join(" · ") || "Legacy entry"
    );
  }
  const emotions = entry.emotions;
  if (emotions.length) {
    return compact && emotions.length > 2
      ? `${emotions.slice(0, 2).join(", ")} +${emotions.length - 2}`
      : emotions.join(", ");
  }
  // When no emotion was chosen, never guess one from the ratings or preview private notes.
  if (compact) {
    const definition = questionnaireFor(entry.questionnaire_version);
    if (!definition) return "Update the app to view these ratings.";
    const answers = definition.questions.filter(({ key }) => entry[key] !== null);
    if (answers.length === 1) return `${answers[0].title} ${entry[answers[0].key]}/7`;
  }
  return checkInType(entry);
}

// Keep list and detail times in the device zone. Calendar arithmetic also handles 23/25-hour days.
export function diaryDays<T extends Pick<DiaryEntry, "observed_at">>(
  entries: T[],
  now = new Date()
) {
  const today = now.toDateString();
  const yesterday = new Date(now.getFullYear(), now.getMonth(), now.getDate() - 1).toDateString();
  const groups = new Map<string, T[]>();
  for (const entry of entries) {
    const key = new Date(entry.observed_at).toDateString();
    const group = groups.get(key);
    if (group) group.push(entry);
    else groups.set(key, [entry]);
  }
  return Array.from(groups, ([key, items]) => {
    const date = new Date(items[0].observed_at);
    return {
      key,
      items,
      day:
        key === today
          ? "Today"
          : key === yesterday
            ? "Yesterday"
            : date.toLocaleDateString(undefined, { weekday: "long" }),
      date: date.toLocaleDateString(undefined, {
        month: "short",
        day: "numeric",
        year: date.getFullYear() === now.getFullYear() ? undefined : "numeric"
      })
    };
  });
}

export function checkInTime(observedAt: string) {
  return new Date(observedAt).toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });
}

export function recordedTime(entry: DiaryEntry) {
  const date = new Date(entry.observed_at);
  try {
    return date.toLocaleString(undefined, {
      timeZone: entry.time_zone ?? undefined,
      month: "short",
      day: "numeric",
      year: "numeric",
      hour: "numeric",
      minute: "2-digit",
      timeZoneName: "short"
    });
  } catch {
    // Older device time zone databases may not recognise the original zone.
    return date.toUTCString();
  }
}
