import { CryptoDigestAlgorithm, digestStringAsync } from "expo-crypto";
import * as SecureStore from "expo-secure-store";

import { API_BASE_URL } from "../config/env";
import type { Submission } from "../types/diary";

type RetryState = {
  attempts: number;
  nextAttemptAt: number | null;
  issue: "validation" | "conflict" | "access" | "retry" | null;
};
export type PendingRecord = RetryState & { payload: Submission };

// The queue serializes these operations. One encrypted index write commits an insert or
// deletion. Numeric slots keep event IDs and answers out of native storage key names.
type Slot = [eventId: string, slot: number, parts: number];
type Index = { entries: Slot[]; cleanup?: Slot };
const capacity = 40;
const maxParts = 32;
const options = { keychainAccessible: SecureStore.WHEN_UNLOCKED_THIS_DEVICE_ONLY };
const identifiers = ["questionnaire_version", "observed_at", "answered_at", "time_zone"] as const;
const ratings = ["pleasantness", "activation", "energy", "stress"] as const;
const details = ["activity", "social", "location", "note"] as const;
const fields: (keyof Submission)[] = [
  "client_event_id",
  ...identifiers,
  "source",
  "prompt_id",
  ...ratings,
  "emotions",
  ...details
];

class StorageError extends Error {}
export class QueueFull extends StorageError {}

function check(valid: unknown): asserts valid {
  if (!valid) throw new StorageError("Could not verify the saved check-ins on this device.");
}

function parseIndex(raw: string | null): Index {
  if (raw === null) return { entries: [] };
  const index: Index = JSON.parse(raw);
  check(Array.isArray(index.entries));
  const all = index.cleanup ? [...index.entries, index.cleanup] : index.entries;
  const used = new Set<number>();
  for (const entry of all) {
    check(Array.isArray(entry) && entry.length === 3);
    const [id, slot, parts] = entry;
    check(typeof id === "string" && /^[A-Za-z0-9_-]{1,36}$/.test(id));
    check(Number.isInteger(slot) && slot >= 0 && slot < capacity && !used.has(slot));
    check(Number.isInteger(parts) && parts > 0 && parts <= maxParts);
    used.add(slot);
  }
  check(new Set(all.map(([id]) => id)).size === all.length);
  return index;
}

function retryState({ attempts, nextAttemptAt, issue }: RetryState): RetryState {
  check(Number.isSafeInteger(attempts) && attempts >= 0);
  check(nextAttemptAt === null || Number.isSafeInteger(nextAttemptAt));
  check([null, "validation", "conflict", "access", "retry"].includes(issue));
  return { attempts, nextAttemptAt, issue };
}

// Validate the stored shape independently of the currently active questionnaire.
function checkPayload(payload: Submission, id: string) {
  check(Object.keys(payload).length === fields.length);
  check(payload.client_event_id === id);
  check(
    (payload.source === "personal" && payload.prompt_id === null) ||
      (payload.source === "prompt" && typeof payload.prompt_id === "string")
  );
  for (const field of identifiers) {
    check(typeof payload[field] === "string" && payload[field].length > 0);
  }
  for (const field of ratings) {
    const n = payload[field];
    check(n === null || (Number.isInteger(n) && n >= 1 && n <= 7));
  }
  check(
    Array.isArray(payload.emotions) && payload.emotions.every((word) => typeof word === "string")
  );
  for (const field of details) {
    check(payload[field] === null || typeof payload[field] === "string");
  }
}

async function saveIndex(key: string, index: Index) {
  if (!index.entries.length && !index.cleanup) return SecureStore.deleteItemAsync(key);
  const json = JSON.stringify(index);
  parseIndex(json);
  await SecureStore.setItemAsync(key, json, options);
}

async function clean(key: string, { entries, cleanup }: Index) {
  if (!cleanup) return;
  const [, slot, parts] = cleanup;
  for (let i = 0; i < parts; i++) await SecureStore.deleteItemAsync(`${key}.${slot}.${i}`);
  await SecureStore.deleteItemAsync(`${key}.${slot}.retry`);
  await saveIndex(key, { entries });
}

async function useIndex<T>(operation: (key: string, entries: Slot[]) => Promise<T>): Promise<T> {
  try {
    const server = await digestStringAsync(CryptoDigestAlgorithm.SHA256, API_BASE_URL);
    check(/^[a-f0-9]{64}$/i.test(server));
    const key = `mood.pending.v1.${server}`;
    const index = parseIndex(await SecureStore.getItemAsync(key));
    // A crash while staging an insert or erasing a removed record leaves it invisible.
    // Complete that cleanup before reusing its slot, including after a process restart.
    await clean(key, index);
    return await operation(key, index.entries);
  } catch (error) {
    if (error instanceof StorageError) throw error;
    // A native error or JSON parse error may contain input. Keep it off screen and out of logs.
    throw new StorageError("Cannot access protected check-ins. Unlock your device and retry.");
  }
}

async function readPayload(key: string, [id, slot, parts]: Slot): Promise<Submission> {
  let json = "";
  for (let i = 0; i < parts; i++) {
    const piece = await SecureStore.getItemAsync(`${key}.${slot}.${i}`);
    check(piece !== null);
    json += piece;
  }
  const payload: Submission = JSON.parse(json);
  checkPayload(payload, id);
  return payload;
}

export function readQueue(): Promise<PendingRecord[]> {
  return useIndex(async (key, entries) => {
    const records: PendingRecord[] = [];
    for (const entry of entries) {
      const raw = await SecureStore.getItemAsync(`${key}.${entry[1]}.retry`);
      check(raw !== null);
      records.push({ payload: await readPayload(key, entry), ...retryState(JSON.parse(raw)) });
    }
    return records;
  });
}

export function insertPending(record: PendingRecord): Promise<void> {
  return useIndex(async (key, entries) => {
    const id = record.payload.client_event_id;
    checkPayload(record.payload, id);
    const previous = entries.find(([event]) => event === id);
    if (previous) {
      const saved = await readPayload(key, previous);
      check(JSON.stringify(saved, fields) === JSON.stringify(record.payload, fields));
      return;
    }
    if (entries.length === capacity) {
      throw new QueueFull("Pending check-ins are full. Sync or delete an entry and try again.");
    }
    let slot = 0;
    while (entries.some((entry) => entry[1] === slot)) slot++;
    // Each Unicode code point takes at most four UTF-8 bytes. Never split a surrogate pair.
    const chunks = JSON.stringify(record.payload).match(/[\s\S]{1,448}/gu)!;
    const entry: Slot = [id, slot, chunks.length];
    await saveIndex(key, { entries, cleanup: entry });
    for (let i = 0; i < chunks.length; i++) {
      await SecureStore.setItemAsync(`${key}.${slot}.${i}`, chunks[i], options);
    }
    await SecureStore.setItemAsync(
      `${key}.${slot}.retry`,
      JSON.stringify(retryState(record)),
      options
    );
    await saveIndex(key, { entries: [...entries, entry] });
  });
}

export function updatePending(record: PendingRecord): Promise<void> {
  return useIndex(async (key, entries) => {
    const entry = entries.find(([id]) => id === record.payload.client_event_id);
    check(entry);
    // Retry state changes never replace the original submission.
    await SecureStore.setItemAsync(
      `${key}.${entry[1]}.retry`,
      JSON.stringify(retryState(record)),
      options
    );
  });
}

export function removePending(eventId: string): Promise<void> {
  return useIndex(async (key, entries) => {
    const cleanup = entries.find(([id]) => id === eventId);
    if (!cleanup) return;
    const next = { entries: entries.filter(([id]) => id !== eventId), cleanup };
    await saveIndex(key, next);
    await clean(key, next);
  });
}
