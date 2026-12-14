import type { PendingRecord } from "./storage";

const device = new Map<string, string>();
const write = jest.fn(async (key: string, value: string, options: unknown) => {
  if (Buffer.byteLength(value) > 2048) throw new Error("Oversized value");
  device.set(key, value);
});
const erase = jest.fn(async (key: string) => {
  device.delete(key);
});
const read = jest.fn(async (key: string) => device.get(key) ?? null);

function restart(server = "https://diary.example.test") {
  // Recreate the JS runtime with only the device's protected values surviving.
  jest.resetModules();
  jest.doMock("../config/env", () => ({ API_BASE_URL: server }));
  jest.doMock("expo-secure-store", () => ({
    WHEN_UNLOCKED_THIS_DEVICE_ONLY: 6,
    getItemAsync: read,
    setItemAsync: write,
    deleteItemAsync: erase
  }));
  jest.doMock("expo-crypto", () => ({
    CryptoDigestAlgorithm: { SHA256: "sha256" },
    digestStringAsync: async (algorithm: string, input: string) =>
      require("node:crypto").createHash(algorithm).update(input).digest("hex")
  }));
  return require("./storage") as typeof import("./storage");
}

function sample(n = 1): PendingRecord {
  return {
    attempts: 0,
    nextAttemptAt: null,
    issue: null,
    payload: {
      client_event_id: `112af780-37fa-4124-b1ad-${String(n).padStart(12, "0")}`,
      questionnaire_version: "v1",
      source: "prompt",
      prompt_id: "dc050094-4b53-4721-a665-0d5a8b8f9b0e",
      observed_at: "2026-12-14T12:00:00.123Z",
      answered_at: "2026-12-14T12:00:24.000Z",
      time_zone: "America/New_York",
      pleasantness: 4,
      activation: 6,
      energy: 2,
      stress: 3,
      emotions: ["Calm"],
      activity: null,
      social: "alone",
      location: "home",
      note: null
    }
  };
}

beforeEach(() => {
  device.clear();
  jest.clearAllMocks();
});

it("restores the original submission from small protected values for this server only", async () => {
  const record = sample();
  record.payload.note = "🟢夜\n🌙".repeat(500);
  await restart().insertPending(record);
  const restored = await restart().readQueue();
  expect(restored).toEqual([record]);
  expect(JSON.stringify(restored[0].payload)).toBe(JSON.stringify(record.payload));
  await expect(restart("https://other.example.test").readQueue()).resolves.toEqual([]);
  expect(device.size).toBeGreaterThan(3);
  for (const [key, value, options] of write.mock.calls) {
    expect(key).toMatch(/^mood\.pending\.v1\.[a-f0-9]{64}(\.\d+\.(\d+|retry))?$/);
    expect(Buffer.byteLength(value)).toBeLessThanOrEqual(2048);
    expect(Buffer.from(value).toString()).toBe(value);
    expect(options).toEqual({ keychainAccessible: 6 });
  }
});

it("updates only retry metadata and rejects an event ID reused with different answers", async () => {
  const queue = restart();
  const original = sample();
  original.payload = { ...original.payload, source: "personal", prompt_id: null, stress: null };
  await queue.insertPending(original);
  const changed: PendingRecord = {
    ...original,
    attempts: 2,
    issue: "retry",
    nextAttemptAt: 1797290000123,
    payload: { ...original.payload, energy: 7, questionnaire_version: "v2" }
  };
  await queue.updatePending(changed);
  await queue.insertPending(original);
  await expect(queue.insertPending(changed)).rejects.toThrow();
  await expect(restart().readQueue()).resolves.toEqual([{ ...changed, payload: original.payload }]);
});

it("recovers a crash after writing payload chunks but before publishing the entry", async () => {
  const queue = restart();
  const first = sample();
  await queue.insertPending(first);
  const before = new Map(device);
  const second = sample(2);
  second.payload.note = "x".repeat(2000);
  const save = write.getMockImplementation()!;
  write.mockImplementation(async (key, value, options) => {
    if (key.endsWith(".retry")) throw new Error("Interrupted");
    await save(key, value, options);
  });
  try {
    await expect(queue.insertPending(second)).rejects.toThrow();
  } finally {
    write.mockImplementation(save);
  }
  expect(device.size).toBeGreaterThan(before.size);
  await expect(restart().readQueue()).resolves.toEqual([first]);
  expect(device).toEqual(before);
  await queue.insertPending(second);
  await expect(restart().readQueue()).resolves.toEqual([first, second]);
});

it("never resurrects an entry after interrupted cleanup and clears the last private value", async () => {
  const queue = restart();
  const first = sample();
  const second = sample(2);
  first.payload.note = "synthetic".repeat(160);
  await queue.insertPending(first);
  await queue.insertPending(second);
  erase.mockRejectedValueOnce(new Error("Interrupted"));
  await expect(queue.removePending(first.payload.client_event_id)).rejects.toThrow();
  await expect(restart().readQueue()).resolves.toEqual([second]);
  await expect(queue.updatePending(first)).rejects.toThrow();
  await queue.removePending(first.payload.client_event_id);
  await queue.removePending(second.payload.client_event_id);
  expect(device.size).toBe(0);
});

it("bounds the protected index without evicting unsent records", async () => {
  const queue = restart();
  const all = Array.from({ length: 40 }, (_, i) => sample(i + 1));
  for (const record of all) await queue.insertPending(record);
  await expect(queue.insertPending(sample(41))).rejects.toThrow("full");
  await expect(restart().readQueue()).resolves.toEqual(all);
  await queue.removePending(all[2].payload.client_event_id);
  await queue.insertPending(sample(41));
  await expect(restart().readQueue()).resolves.toEqual([
    ...all.filter((_, i) => i !== 2),
    sample(41)
  ]);
});

it("fails closed when protected storage is unavailable or the index is corrupt", async () => {
  const queue = restart();
  read.mockRejectedValueOnce(new Error("sensitive input"));
  await expect(queue.insertPending(sample())).rejects.toThrow("Cannot access protected check-ins");
  expect(write).not.toHaveBeenCalled();
  await queue.insertPending(sample());
  const before = new Map(device);
  read.mockResolvedValueOnce("{sensitive input");
  await expect(queue.insertPending(sample(2))).rejects.toThrow("Cannot access protected check-ins");
  expect(device).toEqual(before);
  await expect(restart().readQueue()).resolves.toEqual([sample()]);
});

it("rejects extra private fields and never publishes missing payload chunks", async () => {
  const queue = restart();
  const extra = sample();
  Object.assign(extra.payload, { owner_key: "synthetic marker" });
  await expect(queue.insertPending(extra)).rejects.toThrow();
  expect(device.size).toBe(0);
  await queue.insertPending(sample());
  const part = [...device.keys()].find((key) => key.endsWith(".0.0"))!;
  const original = device.get(part)!;
  device.delete(part);
  await expect(restart().readQueue()).rejects.toThrow();
  device.set(part, original);
  await expect(restart().readQueue()).resolves.toEqual([sample()]);
});
