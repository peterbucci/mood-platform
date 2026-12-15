export type Window = { enabled: boolean; start: string; end: string };

export type Preferences = {
  enabled: boolean;
  windows: [Window, Window, Window];
  quietStart: string;
  quietEnd: string;
  seed: string;
};

export type PlannedReminder = {
  day: string;
  window: 1 | 2 | 3;
  scheduled_at: string;
  time_zone: string;
};

const windows = [1, 2, 3] as const;
const minuteMs = 60_000;
const dayMinutes = 24 * 60;

export function defaultPreferences(seed: string): Preferences {
  return {
    enabled: false,
    windows: [
      { enabled: true, start: "08:00", end: "11:00" },
      { enabled: true, start: "12:00", end: "15:00" },
      { enabled: true, start: "17:00", end: "20:00" }
    ],
    quietStart: "22:00",
    quietEnd: "07:00",
    seed
  };
}

function validTime(time: string) {
  return typeof time === "string" && /^([01]\d|2[0-3]):[0-5]\d$/.test(time);
}

function minutes(time: string) {
  return Number(time.slice(0, 2)) * 60 + Number(time.slice(3));
}

function wakingMinutes(window: Window, preferences: Preferences) {
  const start = minutes(preferences.quietStart);
  const end = minutes(preferences.quietEnd);
  const eligible: number[] = [];
  const stop = minutes(window.end);
  for (let t = minutes(window.start); t < stop; t++) {
    const quiet = start < end ? t >= start && t < end : t >= start || t < end;
    if (!quiet) eligible.push(t);
  }
  return eligible;
}

export function validatePreferences(p: Preferences): string | null {
  if (
    !p ||
    typeof p.enabled !== "boolean" ||
    typeof p.seed !== "string" ||
    !p.seed.trim() ||
    !Array.isArray(p.windows) ||
    p.windows.length !== 3
  ) {
    return "Set up three reminder windows.";
  }
  if (!validTime(p.quietStart) || !validTime(p.quietEnd)) {
    return "Enter quiet hours in 24-hour HH:mm format.";
  }
  if (p.quietStart === p.quietEnd) return "Choose different start and end times for quiet hours.";
  const enabled: Window[] = [];
  for (const id of windows) {
    const w = p.windows[id - 1];
    if (!w || typeof w.enabled !== "boolean" || !validTime(w.start) || !validTime(w.end)) {
      return `Enter window ${id} times in 24-hour HH:mm format.`;
    }
    if (w.start >= w.end) return `Window ${id} must end later on the same day.`;
    if (!w.enabled) continue;
    if (enabled.some((other) => w.start < other.end && other.start < w.end)) {
      return "Reminder windows cannot overlap.";
    }
    if (!wakingMinutes(w, p).length) return `Window ${id} falls entirely within quiet hours.`;
    enabled.push(w);
  }
  return p.enabled && !enabled.length ? "Enable at least one reminder window." : null;
}

// Seed each draw separately so other windows, previous answers and app restarts cannot
// affect it. Mix the key with FNV-1a and the MurmurHash3 finalizer, rejecting modulo bias.
function draw(key: string, count: number) {
  let hash = 0x811c9dc5;
  for (let i = 0; i < key.length; i++) hash = Math.imul(hash ^ key.charCodeAt(i), 0x01000193);
  const limit = Math.floor(2 ** 32 / count) * count;
  for (;;) {
    hash = (hash + 0x9e3779b9) >>> 0;
    let x = Math.imul(hash ^ (hash >>> 16), 0x85ebca6b);
    x = Math.imul(x ^ (x >>> 13), 0xc2b2ae35);
    x = (x ^ (x >>> 16)) >>> 0;
    if (x < limit) return x % count;
  }
}

// Work in integer minutes. A local minute has the date and time fields of that zone
// expressed on a uniform calendar so successive local days advance exactly one day.
function localClock(zone: string) {
  const formatter = new Intl.DateTimeFormat("en-US", {
    timeZone: zone,
    year: "numeric",
    month: "numeric",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23"
  });
  return (utc: number) => {
    const values: Record<string, number> = {};
    for (const { type, value } of formatter.formatToParts(utc * minuteMs)) {
      if (type !== "literal") values[type] = Number(value);
    }
    return (
      Date.UTC(values.year, values.month - 1, values.day, values.hour % 24, values.minute) /
      minuteMs
    );
  };
}

// Probe twice daily and locate transitions by binary search. This keeps Intl calls
// proportional to days, even for long windows. The padding covers both sides of UTC.
function localRanges(first: number, end: number, local: (utc: number) => number) {
  const ranges: { start: number; end: number; offset: number }[] = [];
  let start = first - dayMinutes;
  let offset = local(start) - start;
  const step = dayMinutes / 2;
  for (let probe = start + step; probe <= end + dayMinutes; probe += step) {
    const next = local(probe) - probe;
    if (next === offset) continue;
    let low = probe - step;
    let high = probe;
    while (low + 1 < high) {
      const mid = Math.floor((low + high) / 2);
      if (local(mid) - mid === offset) low = mid;
      else high = mid;
    }
    ranges.push({ start: start + offset, end: high + offset, offset });
    start = high;
    offset = next;
  }
  ranges.push({ start: start + offset, end: end + dayMinutes + offset, offset });
  return ranges;
}

export function planReminders(
  p: Preferences,
  now: Date,
  zone: string,
  days: number
): PlannedReminder[] {
  if (!p.enabled || validatePreferences(p) || !Number.isSafeInteger(days) || days < 1) return [];
  const local = localClock(zone);
  const first = Math.floor(local(Math.floor(now.getTime() / minuteMs)) / dayMinutes) * dayMinutes;
  const end = first + days * dayMinutes;
  const ranges = localRanges(first, end, local);
  const plans: PlannedReminder[] = [];
  for (const id of windows) {
    const window = p.windows[id - 1];
    if (!window.enabled) continue;
    const minutes = wakingMinutes(window, p);
    for (let midnight = first; midnight < end; midnight += dayMinutes) {
      const choices: number[] = [];
      for (const minute of minutes) {
        const wall = midnight + minute;
        // Exclude nonexistent minutes. A repeated minute has one chance, on its first occurrence.
        const range = ranges.find((item) => item.start <= wall && wall < item.end);
        if (range) choices.push(wall - range.offset);
      }
      if (!choices.length) continue;
      const day = new Date(midnight * minuteMs).toISOString().slice(0, 10);
      const utc = choices[draw(`${p.seed}/${day}/${id}`, choices.length)] * minuteMs;
      // Draw from the entire window before checking the clock. Never replace a missed reminder.
      if (utc > now.getTime()) {
        plans.push({ day, window: id, scheduled_at: new Date(utc).toISOString(), time_zone: zone });
      }
    }
  }
  return plans.sort((a, b) => a.scheduled_at.localeCompare(b.scheduled_at));
}
