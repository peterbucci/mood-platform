import type { ReminderState } from "./model";
import { defaultPreferences } from "./schedule";

const device = new Map<string, string>();
const write = jest.fn(async (key: string, value: string, options: unknown) => {
  if (Buffer.byteLength(value) > 2048) throw new Error("Oversized value");
  device.set(key, value);
});
const read = jest.fn(async (key: string) => device.get(key) ?? null);
const erase = jest.fn(async (key: string) => {
  device.delete(key);
});

function restart(server = "https://diary.example.test") {
  jest.resetModules();
  jest.doMock("../config/env", () => ({ API_BASE_URL: server }));
  jest.doMock("expo-crypto", () => ({
    CryptoDigestAlgorithm: { SHA256: "sha256" },
    digestStringAsync: async (algorithm: string, value: string) =>
      require("node:crypto").createHash(algorithm).update(value).digest("hex")
  }));
  jest.doMock("expo-secure-store", () => ({
    WHEN_UNLOCKED_THIS_DEVICE_ONLY: 6,
    getItemAsync: read,
    setItemAsync: write,
    deleteItemAsync: erase
  }));
  return require("./storage") as typeof import("./storage");
}

function sample(count = 42): ReminderState {
  return {
    deviceId: "synthetic-device",
    preferences: { ...defaultPreferences("synthetic"), enabled: true },
    events: Array.from({ length: count }, (_, i) => {
      const scheduled = new Date(
        Date.UTC(2026, 11, 1 + Math.floor(i / 3), 8 + (i % 3) * 4)
      ).toISOString();
      return {
        day: scheduled.slice(0, 10),
        window: ([1, 2, 3] as const)[i % 3],
        scheduled_at: scheduled,
        time_zone: "UTC",
        questionnaire_version: "v1",
        prompt_id: "112af780-37fa-4124-b1ad-" + String(i).padStart(12, "0"),
        armed: true,
        dirty: false
      };
    })
  };
}

beforeEach(() => {
  device.clear();
  jest.clearAllMocks();
});

it("restores 42 reminders, preserving unknown delivery and optional timestamps only for this server", async () => {
  const state = sample();
  state.preferences.seed = "synthetic 💠";
  state.events[0].delivered_at = state.events[0].scheduled_at;
  state.events[1].started_at = state.events[1].scheduled_at;
  state.events[1].finished = true;
  state.events[2].cancelled_at = state.events[1].scheduled_at;
  await expect(restart().readReminders()).resolves.toBeNull();
  await restart().saveReminders(state);
  expect(device.size).toBeGreaterThan(3);
  for (const [key, value, options] of write.mock.calls) {
    expect(key).toMatch(/^mood\.reminders\.v1\.[a-f0-9]{64}(\.\d+[ab])?$/);
    expect(Buffer.byteLength(value)).toBeLessThanOrEqual(2048);
    expect(options).toEqual({ keychainAccessible: 6 });
  }
  await expect(restart("https://other.example.test").readReminders()).resolves.toBeNull();
  await expect(restart().readReminders()).resolves.toEqual(state);
});

it("reuses unchanged chunks and clears retired private data when the history shrinks", async () => {
  const state = sample(168);
  const storage = restart();
  await storage.saveReminders(state);
  write.mockClear();
  await storage.saveReminders(state);
  expect(write).not.toHaveBeenCalled();
  state.events[0].armed = false;
  await storage.saveReminders(state);
  expect(write.mock.calls.filter(([key]) => /\.\d+[ab]$/.test(key))).toHaveLength(1);
  await expect(restart().readReminders()).resolves.toEqual(state);
  await storage.saveReminders(sample(0));
  expect(device.size).toBe(2);
  await expect(restart().readReminders()).resolves.toEqual(sample(0));
});

it("keeps only reminder fields and rejects duplicate prompt IDs before writing", async () => {
  const storage = restart();
  const state = sample(2);
  Object.assign(state.events[0], { answer: "private answer" });
  Object.assign(state.preferences, { ownerKey: "private key" });
  await storage.saveReminders(state);
  expect([...device.values()].join("")).not.toContain("private");
  write.mockClear();
  state.events[1].prompt_id = state.events[0].prompt_id;
  await expect(storage.saveReminders(state)).rejects.toThrow();
  expect(write).not.toHaveBeenCalled();
  await expect(restart().readReminders()).resolves.toEqual(sample(2));
});

it.each([false, true])(
  "recovers a crash before the snapshot switch with earlier data %s",
  async (existing) => {
    const storage = restart();
    if (existing) await storage.saveReminders(sample(4));
    const before = new Map(device);
    const save = write.getMockImplementation()!;
    write.mockImplementation(async (key, value, options) => {
      if (key.endsWith(".2a")) throw new Error("Interrupted");
      await save(key, value, options);
    });
    try {
      await expect(storage.saveReminders(sample())).rejects.toThrow();
    } finally {
      write.mockImplementation(save);
    }
    expect(device.size).toBeGreaterThan(before.size);
    await expect(restart().readReminders()).resolves.toEqual(existing ? sample(4) : null);
    expect(device).toEqual(before);
  }
);

it("keeps the new generation after an interrupted cleanup and removes old data on restart", async () => {
  const storage = restart();
  await storage.saveReminders(sample());
  erase.mockRejectedValueOnce(new Error("Interrupted"));
  await expect(storage.saveReminders(sample(0))).rejects.toThrow();
  await expect(restart().readReminders()).resolves.toEqual(sample(0));
  expect(device.size).toBe(2);
});

it("rejects missing chunks and native failures without exposing private detail", async () => {
  const storage = restart();
  read.mockRejectedValueOnce(new Error("private text"));
  await expect(storage.readReminders()).rejects.toThrow("Cannot access protected reminders");
  expect(write).not.toHaveBeenCalled();
  await storage.saveReminders(sample());
  const key = [...device.keys()].find((key) => key.endsWith(".0a"))!;
  const original = device.get(key)!;
  device.delete(key);
  await expect(storage.readReminders()).rejects.toThrow("Cannot access protected reminders");
  device.set(key, "{private text");
  await expect(storage.readReminders()).rejects.toThrow("Cannot access protected reminders");
  device.set(key, original);
  await expect(restart().readReminders()).resolves.toEqual(sample());
});
