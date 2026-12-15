import { CryptoDigestAlgorithm, digestStringAsync } from "expo-crypto";
import * as SecureStore from "expo-secure-store";

import { API_BASE_URL } from "../config/env";
import type { Reminder, ReminderState } from "./model";
import { validatePreferences } from "./schedule";

const options = { keychainAccessible: SecureStore.WHEN_UNLOCKED_THIS_DEVICE_ONLY };
const maxBytes = 1800;
const fields = [
  "deviceId",
  "preferences",
  "enabled",
  "seed",
  "windows",
  "start",
  "end",
  "quietStart",
  "quietEnd",
  "day",
  "window",
  "scheduled_at",
  "time_zone",
  "prompt_id",
  "questionnaire_version",
  "armed",
  "dirty",
  "started_at",
  "delivered_at",
  "cancelled_at",
  "finished"
];

function check(condition: unknown): asserts condition {
  if (!condition) throw new Error("Invalid reminder snapshot");
}

function validate(state: ReminderState) {
  check(
    typeof state.deviceId === "string" && state.deviceId && !validatePreferences(state.preferences)
  );
  const seen = new Set<string>();
  for (const event of state.events) {
    check(typeof event.prompt_id === "string" && event.prompt_id && !seen.has(event.prompt_id));
    seen.add(event.prompt_id);
    check([1, 2, 3].includes(event.window) && typeof event.day === "string");
    check(typeof event.time_zone === "string" && typeof event.questionnaire_version === "string");
    check(typeof event.armed === "boolean" && typeof event.dirty === "boolean");
    check(event.finished === undefined || typeof event.finished === "boolean");
    check(typeof event.scheduled_at === "string");
    for (const time of [
      event.scheduled_at,
      event.started_at,
      event.delivered_at,
      event.cancelled_at
    ]) {
      check(time === undefined || (typeof time === "string" && Number.isFinite(Date.parse(time))));
    }
  }
}

// Pack whole records. A changed flag or timestamp usually affects just one protected value.
function chunks({ deviceId, preferences, events }: ReminderState) {
  const parts: string[] = [];
  let part = "";
  for (const row of [{ deviceId, preferences }, ...events]) {
    const line = JSON.stringify(row, fields).replace(
      /[^\x00-\x7f]/g,
      (c) => "\\u" + c.charCodeAt(0).toString(16).padStart(4, "0")
    );
    check(line.length <= maxBytes);
    if (part.length + 1 + line.length > maxBytes) {
      parts.push(part);
      part = "";
    }
    part = part ? part + "\n" + line : line;
  }
  parts.push(part);
  check(parts.length <= 850);
  return parts;
}

function write(key: string, value: string) {
  return SecureStore.setItemAsync(key, value, options);
}

// Each position uses either slot a or b. The first string is the committed snapshot.
// The second lists staged or retired slots. Interrupted cleanup can safely run again.
async function clean(key: string, active: string, stale: string) {
  if (!stale) return;
  for (let i = 0; i < stale.length; i++) {
    if (active[i] !== stale[i]) await SecureStore.deleteItemAsync(key + "." + i + stale[i]);
  }
  if (active) await write(key, active + ".");
  else await SecureStore.deleteItemAsync(key);
}

// The reminder controller serializes all reads and saves.
async function withSnapshot<T>(
  operation: (key: string, active: string, parts: string[]) => Promise<T>
) {
  try {
    const server = await digestStringAsync(CryptoDigestAlgorithm.SHA256, API_BASE_URL);
    check(/^[a-f0-9]{64}$/i.test(server));
    const key = "mood.reminders.v1." + server;
    const index = await SecureStore.getItemAsync(key);
    if (index === null) return await operation(key, "", []);
    check(/^[ab]{0,850}\.[ab]{0,850}$/.test(index));
    const [active, stale] = index.split(".");
    await clean(key, active, stale);
    const parts: string[] = [];
    for (let i = 0; i < active.length; i++) {
      const part = await SecureStore.getItemAsync(key + "." + i + active[i]);
      check(part);
      parts.push(part);
    }
    return await operation(key, active, parts);
  } catch {
    // Native and parser errors may include private data.
    throw new Error("Cannot access protected reminders. Unlock your device and try again.");
  }
}

export function readReminders(): Promise<ReminderState | null> {
  return withSnapshot(async (_, active, parts) => {
    if (!active) return null;
    const [header, ...lines] = parts.join("\n").split("\n");
    const { deviceId, preferences } = JSON.parse(header);
    const events: Reminder[] = lines.map((line) => JSON.parse(line));
    const state = { deviceId, preferences, events };
    validate(state);
    return state;
  });
}

export function saveReminders(state: ReminderState): Promise<void> {
  return withSnapshot(async (key, active, previous) => {
    validate(state);
    const parts = chunks(state);
    const next = parts
      .map((part, i) => (part === previous[i] ? active[i] : active[i] === "a" ? "b" : "a"))
      .join("");
    if (active === next) return;
    await write(key, active + "." + next);
    for (let i = 0; i < next.length; i++) {
      if (next[i] !== active[i]) await write(key + "." + i + next[i], parts[i]);
    }
    await write(key, next + "." + active);
    await clean(key, next, active);
  });
}
