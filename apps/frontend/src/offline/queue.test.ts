import * as SecureStore from "expo-secure-store";

import { apiGet } from "../api/client";
import { saveEntry } from "../api/diary";
import { createApiError } from "../api/errors";
import { readOwnerKey } from "../api/ownerKey";
import type { DiaryEntry, Submission } from "../types/diary";
import { initialAnswers } from "../utils/questionnaire";
import { PendingQueue } from "./queue";
import { insertPending, readQueue } from "./storage";

jest.mock("../api/client", () => ({ apiGet: jest.fn() }));
jest.mock("../api/diary", () => ({ saveEntry: jest.fn() }));
jest.mock("../api/ownerKey", () => ({ readOwnerKey: jest.fn() }));
jest.mock("expo-crypto", () => ({
  CryptoDigestAlgorithm: { SHA256: "sha256" },
  digestStringAsync: async () => "a".repeat(64)
}));
jest.mock("expo-secure-store", () => ({
  setItemAsync: jest.fn(),
  deleteItemAsync: jest.fn(),
  getItemAsync: jest.fn()
}));

const device = new Map<string, string>();
const post = jest.mocked(saveEntry);
const health = jest.mocked(apiGet);
const payload: Submission = {
  ...initialAnswers(),
  client_event_id: "5210971d-a0e4-4b71-a840-5a10c090abc8",
  source: "prompt",
  prompt_id: "07b2dd36-86ec-4aba-af76-14786bbde917",
  questionnaire_version: "v1",
  observed_at: "2026-12-14T14:15:00.123Z",
  answered_at: "2026-12-14T14:15:16.000Z",
  time_zone: "America/New_York",
  pleasantness: 3,
  activation: 7,
  energy: 4,
  stress: 5,
  note: "synthetic private note"
};
const eventId = payload.client_event_id;
const ack = { id: "saved", client_event_id: eventId } as DiaryEntry;
const personal: Submission = { ...payload, source: "personal", prompt_id: null, energy: null };
const tick = (ms = 0) => jest.advanceTimersByTimeAsync(ms);
let queue: PendingQueue;

beforeEach(async () => {
  jest.resetAllMocks();
  jest.useFakeTimers();
  device.clear();
  jest.mocked(readOwnerKey).mockResolvedValue("synthetic-access");
  jest.mocked(SecureStore.getItemAsync).mockImplementation(async (key) => device.get(key) ?? null);
  jest.mocked(SecureStore.setItemAsync).mockImplementation(async (key, value) => {
    device.set(key, value);
  });
  jest.mocked(SecureStore.deleteItemAsync).mockImplementation(async (key) => {
    device.delete(key);
  });
  queue = new PendingQueue();
  await queue.resume();
});

afterEach(() => {
  queue.pause();
  jest.useRealTimers();
});

it("survives airplane mode and restart, bounds writes during an outage and replays the original event", async () => {
  post.mockRejectedValueOnce(new Error("Airplane mode")).mockResolvedValue(ack);
  health.mockRejectedValueOnce(new Error("Still offline")).mockResolvedValue(undefined);
  await queue.enqueue(payload);
  expect((await readQueue())[0].payload).toEqual(payload);
  expect(post).not.toHaveBeenCalled();
  queue.pause();
  queue = new PendingQueue();
  await queue.resume();
  await tick();
  expect(post).toHaveBeenCalledTimes(1);
  expect(queue.getSnapshot().entries[0].status).toBe("pending");
  expect(JSON.stringify(queue.getSnapshot())).not.toContain(payload.note!);
  await tick(2_000);
  expect(health).toHaveBeenCalledWith("/health/live", expect.objectContaining({ parseAs: "none" }));
  expect(post).toHaveBeenCalledTimes(1);
  await tick(15_010);
  expect(post.mock.calls.map(([body]) => body)).toEqual([payload, payload]);
  expect(queue.getSnapshot()).toMatchObject({
    entries: [],
    syncVersion: 1,
    lastSent: { eventId, entryId: "saved" }
  });
  expect(device.size).toBe(0);
});

it("replays after an ambiguous timeout without duplicating the server event or filling nulls", async () => {
  const server = new Map<string, Submission>();
  post.mockImplementation(async (body, signal) => {
    if (server.has(body.client_event_id)) return ack;
    server.set(body.client_event_id, body);
    return new Promise((_, reject) => {
      signal.addEventListener("abort", () => reject(new Error("Acknowledgement lost")));
    });
  });
  await queue.enqueue(personal);
  await tick(10_001);
  expect(server.size).toBe(1);
  queue.pause();
  queue = new PendingQueue();
  await queue.resume();
  await tick(5_000);
  expect(post.mock.calls.map(([body]) => body)).toEqual([personal, personal]);
  expect([...server.values()]).toEqual([personal]);
  expect(await readQueue()).toEqual([]);
});

it("deleting before dispatch or during backoff prevents any later upload", async () => {
  post.mockRejectedValue(new Error("Offline"));
  await queue.enqueue(payload);
  await queue.deleteEntry(eventId);
  await tick(1_000);
  expect(post).not.toHaveBeenCalled();
  await queue.enqueue(personal);
  await tick();
  expect(post).toHaveBeenCalledTimes(1);
  await queue.deleteEntry(eventId);
  queue.pause();
  await queue.resume();
  await tick(90_000);
  expect(post).toHaveBeenCalledTimes(1);
  expect(device.size).toBe(0);
});

it("cancels a queued dispatch even during the write-ahead update", async () => {
  await queue.enqueue(payload);
  let finish!: () => void;
  jest.mocked(SecureStore.setItemAsync).mockImplementationOnce(
    () =>
      new Promise<void>((resolve) => {
        finish = resolve;
      })
  );
  await tick();
  const deleting = queue.deleteEntry(eventId);
  finish();
  await deleting;
  await tick(5_000);
  expect(post).not.toHaveBeenCalled();
  expect(await readQueue()).toEqual([]);
});

it("drops a late response after deleting in flight, with no orphan retries", async () => {
  let complete!: (value: DiaryEntry) => void;
  post.mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        complete = resolve;
      })
  );
  await queue.enqueue(payload);
  await tick();
  await queue.deleteEntry(eventId);
  expect(post.mock.calls[0][1].aborted).toBe(true);
  complete(ack);
  await tick(20_000);
  expect(post).toHaveBeenCalledTimes(1);
  expect(queue.getSnapshot()).toMatchObject({ entries: [], syncVersion: 0 });
});

it.each([
  [409, "conflict"],
  [422, "validation"],
  [401, "access"]
] as const)(
  "blocks automatic retries for HTTP %i and keeps an actionable %s state across restart",
  async (status, issue) => {
    post
      .mockRejectedValueOnce(createApiError({ status, message: "sensitive response" }))
      .mockResolvedValue(ack);
    await queue.enqueue(personal);
    await tick();
    queue.pause();
    await queue.resume();
    await tick(100_000);
    expect(post).toHaveBeenCalledTimes(1);
    expect(queue.getSnapshot().entries[0].status).toBe(issue);
    expect(JSON.stringify(queue.getSnapshot())).not.toContain("sensitive response");
    if (status === 401) await queue.resume(true);
    else if (status === 422) await queue.retryEntry(eventId);
    else await queue.deleteEntry(eventId);
    await tick();
    expect(queue.getSnapshot().entries).toEqual([]);
  }
);

it("caps retries persistently and deduplicates concurrent manual retries", async () => {
  post.mockRejectedValue(createApiError({ status: 503, message: "Unavailable" }));
  await queue.enqueue(personal);
  await tick(200_000);
  expect(post).toHaveBeenCalledTimes(5);
  queue.pause();
  await queue.resume();
  await tick(80_000);
  expect(post).toHaveBeenCalledTimes(5);
  expect(queue.getSnapshot().entries[0].status).toBe("retry");
  post.mockResolvedValue(ack);
  await Promise.all([queue.retryEntry(eventId), queue.retryEntry(eventId)]);
  await tick();
  expect(post).toHaveBeenCalledTimes(6);
  expect(await readQueue()).toEqual([]);
});

it("requires enrollment and hides stored entries when the key is forgotten", async () => {
  await queue.enqueue(personal);
  queue.pause();
  jest.mocked(readOwnerKey).mockResolvedValue(null);
  await queue.resume();
  await expect(queue.enqueue(payload)).rejects.toMatchObject({ status: 401 });
  await tick(5_000);
  expect(queue.getSnapshot().entries).toEqual([]);
  expect(post).not.toHaveBeenCalled();
  expect(await readQueue()).toHaveLength(1);
});

it("keeps the queue usable when out of space", async () => {
  for (let n = 0; n < 40; n++) {
    await insertPending({
      payload: { ...personal, client_event_id: String(n) },
      attempts: 0,
      issue: null,
      nextAttemptAt: 0
    });
  }
  await queue.resume();
  await expect(queue.enqueue(payload)).rejects.toThrow(/full/);
  expect(queue.getSnapshot().storageError).toBe(false);
  expect(queue.getSnapshot().entries).toHaveLength(40);
  await queue.deleteEntry("0");
  await queue.enqueue(payload);
  expect(queue.getSnapshot().entries).toHaveLength(40);
});

it("ignores a stale access rejection after the owner verifies a replacement key", async () => {
  let rejectOld!: (error: unknown) => void;
  post
    .mockImplementationOnce(
      () =>
        new Promise((_, reject) => {
          rejectOld = reject;
        })
    )
    .mockResolvedValueOnce(ack);
  await queue.enqueue(personal);
  await tick();
  await queue.resume(true);
  expect(post.mock.calls[0][1].aborted).toBe(true);
  rejectOld(createApiError({ status: 401, message: "Expired" }));
  await tick(3_000);
  expect(post).toHaveBeenCalledTimes(2);
  expect(queue.getSnapshot()).toMatchObject({ entries: [], syncVersion: 1 });
});

it("accepts another check-in during a slow upload and requires the matching receipt", async () => {
  let finish!: (value: DiaryEntry) => void;
  post
    .mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          finish = resolve;
        })
    )
    .mockResolvedValueOnce({ ...ack, client_event_id: "second" })
    .mockResolvedValueOnce(ack);
  await queue.enqueue(personal);
  await tick();
  await queue.enqueue({ ...personal, client_event_id: "second" });
  expect(await readQueue()).toHaveLength(2);
  finish({ ...ack, client_event_id: "wrong" });
  await tick(10);
  expect(queue.getSnapshot().syncVersion).toBe(0);
  expect(await readQueue()).toHaveLength(2);
  await queue.retryEntry("second");
  await tick(2_100);
  expect(queue.getSnapshot()).toMatchObject({ entries: [], syncVersion: 2 });
});

it("does not claim success or upload anything on a failed protected write", async () => {
  jest.mocked(SecureStore.setItemAsync).mockRejectedValueOnce(new Error("Private exception"));
  await expect(queue.enqueue(payload)).rejects.toThrow("Cannot access protected check-ins");
  await tick();
  expect(post).not.toHaveBeenCalled();
  expect(queue.getSnapshot().storageError).toBe(true);
  await queue.enqueue(payload);
  expect(queue.getSnapshot().storageError).toBe(false);
});
