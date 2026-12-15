import { randomUUID } from "expo-crypto";

import { readOwnerKey } from "../api/ownerKey";
import { syncPrompts } from "../api/prompts";
import { ReminderController } from "./controller";
import type { NotificationDriver, Reminder, ReminderState, ReminderView } from "./model";
import { readReminders, saveReminders } from "./storage";

jest.mock("expo-crypto", () => ({ randomUUID: jest.fn() }));
jest.mock("../api/ownerKey", () => ({ readOwnerKey: jest.fn() }));
jest.mock("../api/prompts", () => ({ syncPrompts: jest.fn() }));
jest.mock("./storage", () => ({ readReminders: jest.fn(), saveReminders: jest.fn() }));

const sync = jest.mocked(syncPrompts);
const pending = new Set<string>();
const receipt = { server_time: "2026-12-14T07:30:00.000Z", conflicts: [] };
const settle = () => jest.advanceTimersByTimeAsync(0);
let bytes: string | null;
let driver: jest.Mocked<NotificationDriver>;
let controller: ReminderController;
let view: ReminderView;
let zone: string;

function stored(): ReminderState {
  if (!bytes) throw new Error("Expected a persisted schedule.");
  return JSON.parse(bytes);
}

function createController() {
  return new ReminderController(
    driver,
    (next) => {
      view = next;
    },
    () => new Date(),
    () => zone
  );
}

async function restart() {
  controller.pause();
  controller = createController();
  await controller.resume();
  await settle();
}

async function enable() {
  await controller.refresh({
    ...view.preferences!,
    enabled: true,
    windows: [
      { enabled: true, start: "08:00", end: "08:01" },
      { enabled: true, start: "12:00", end: "12:01" },
      { enabled: true, start: "17:00", end: "17:01" }
    ]
  });
  await settle();
}

beforeEach(async () => {
  jest.resetAllMocks();
  jest.useFakeTimers();
  jest.setSystemTime(new Date(receipt.server_time));
  zone = "UTC";
  let id = 0;
  jest
    .mocked(randomUUID)
    .mockImplementation(() => `00000000-0000-4000-8000-${String(++id).padStart(12, "0")}`);
  jest.mocked(readOwnerKey).mockResolvedValue("synthetic");
  sync.mockResolvedValue(receipt);
  bytes = null;
  // Force a real serialization boundary so changing memory cannot change a stored event.
  jest.mocked(readReminders).mockImplementation(async () => (bytes ? stored() : null));
  jest.mocked(saveReminders).mockImplementation(async (state) => {
    bytes = JSON.stringify(state);
  });
  pending.clear();
  driver = {
    authorized: jest.fn(async (_request: boolean) => true),
    pending: jest.fn(async () => [...pending]),
    schedule: jest.fn(async (event: Reminder) => {
      pending.add(event.prompt_id);
    }),
    cancel: jest.fn(async (id: string) => {
      pending.delete(id);
    })
  };
  controller = createController();
  await controller.resume();
});

afterEach(() => {
  controller.pause();
  jest.useRealTimers();
});

it("requires opt-in and respects notification denial without re-prompting on restart", async () => {
  expect(view.status).toBe("off");
  expect(driver.authorized).not.toHaveBeenCalled();
  driver.authorized.mockResolvedValue(false);
  await enable();
  expect(view.status).toBe("denied");
  expect(view.preferences?.enabled).toBe(false);
  await restart();
  expect(driver.authorized.mock.calls).toEqual([[true]]);
  expect(driver.schedule).not.toHaveBeenCalled();
  expect(sync).not.toHaveBeenCalled();
});

it("identifies a permission failure and lets the user retry without a partial schedule", async () => {
  driver.authorized.mockRejectedValueOnce(new Error("native details"));
  await expect(enable()).rejects.toMatchObject({ step: "permission" });
  expect(view.preferences?.enabled).toBe(false);
  expect(driver.schedule).not.toHaveBeenCalled();
  await enable();
  expect(view.status).toBe("ready");
});

it("does not enable reminders on resume if saving the opt-in failed", async () => {
  jest.mocked(saveReminders).mockRejectedValueOnce(new Error("private details"));
  await expect(enable()).rejects.toMatchObject({ step: "storage" });
  expect(view.preferences?.enabled).toBe(false);
  await controller.resume();
  expect(driver.schedule).not.toHaveBeenCalled();
  expect(sync).not.toHaveBeenCalled();
});

it("reuses the same identities across repeated refreshes and restores only missing OS alarms", async () => {
  await enable();
  expect(view.status).toBe("ready");
  const saved = stored();
  expect(view.deviceId).toBe(saved.deviceId);
  expect(pending.size).toBe(42);
  expect(saved.events.every((event) => event.armed && !event.dirty)).toBe(true);
  await Promise.all([controller.refresh(), controller.refresh()]);
  await restart();
  expect(stored()).toEqual(saved);
  expect(driver.schedule).toHaveBeenCalledTimes(42);
  expect(driver.authorized).toHaveBeenLastCalledWith(false);
  const lost = saved.events[1];
  pending.delete(lost.prompt_id);
  await restart();
  expect(driver.schedule).toHaveBeenCalledTimes(43);
  expect(driver.schedule).toHaveBeenLastCalledWith(
    expect.objectContaining({
      prompt_id: lost.prompt_id,
      scheduled_at: lost.scheduled_at
    })
  );
  expect(driver.cancel).not.toHaveBeenCalled();
  expect(pending.size).toBe(42);
});

it.each(["disabled", "denied", "forgotten"])(
  "cancels only future opportunities when %s",
  async (reason) => {
    await enable();
    const [elapsed, future] = stored().events;
    pending.delete(elapsed.prompt_id);
    jest.setSystemTime(new Date("2026-12-14T09:00:00Z"));
    if (reason === "denied") driver.authorized.mockResolvedValue(false);
    if (reason === "forgotten") jest.mocked(readOwnerKey).mockResolvedValue(null);
    await controller.refresh(
      reason === "disabled" ? { ...view.preferences!, enabled: false } : undefined
    );
    await settle();
    expect(view.status).toBe(reason === "denied" ? "denied" : "off");
    if (reason === "forgotten") {
      expect(view.preferences).toBeNull();
      expect(view.deviceId).toBeUndefined();
    }
    expect(pending.size).toBe(0);
    expect(driver.cancel).toHaveBeenCalledTimes(41);
    expect(stored().events[0]).toEqual(elapsed);
    expect(
      stored()
        .events.slice(1)
        .every((event) => event.cancelled_at === new Date().toISOString())
    ).toBe(true);
    expect(await controller.open(future.prompt_id)).toBeNull();
    expect(await controller.open(elapsed.prompt_id)).toBeNull();
    await restart();
    expect(driver.schedule).toHaveBeenCalledTimes(42);
  }
);

it("re-plans future local times after travel and quiet-hour edits without replacing a missed draw", async () => {
  await enable();
  const [missed, noon] = stored().events;
  pending.delete(missed.prompt_id);
  jest.setSystemTime(new Date("2026-12-14T09:00:00Z"));
  zone = "America/New_York"; // Now 04:00 locally. The 08:00 opportunity was already consumed.
  await controller.refresh();
  await settle();
  const active = () => stored().events.filter((event) => pending.has(event.prompt_id));
  expect(active()).toHaveLength(41);
  expect(
    active()
      .filter((e) => e.day === missed.day)
      .map((e) => e.scheduled_at)
  ).toEqual(["2026-12-14T17:00:00.000Z", "2026-12-14T22:00:00.000Z"]);
  expect(await controller.open(noon.prompt_id)).toBeNull();
  const prefs = view.preferences!;
  await controller.refresh({
    ...prefs,
    quietEnd: "09:00",
    windows: [{ ...prefs.windows[0], end: "09:01" }, prefs.windows[1], prefs.windows[2]]
  });
  await settle();
  const mornings = active().filter((e) => e.window === 1);
  expect(mornings).toHaveLength(13);
  expect(
    mornings.every((e) => e.time_zone === zone && e.scheduled_at.endsWith("T14:00:00.000Z"))
  ).toBe(true);
  expect(stored().events[0]).toEqual(missed);
});

it("keeps a single start on repeated taps, leaves delivery unknown and ignores finished responses", async () => {
  await enable();
  const { prompt_id: id, questionnaire_version } = stored().events[0];
  expect(await controller.open("unknown")).toBeNull();
  expect(await controller.open(id)).toBeNull();
  pending.delete(id);
  const first = "2026-12-14T08:01:00.000Z";
  jest.setSystemTime(new Date(first));
  const link = { promptId: id, questionnaireVersion: questionnaire_version };
  expect(await Promise.all([controller.open(id), controller.open(id)])).toEqual([link, link]);
  expect(stored().events[0].started_at).toBeUndefined();
  await controller.record(id, "started_at", first);
  await controller.record(id, "started_at", "2026-12-14T08:01:08Z");
  await controller.record(id, "delivered_at", "invalid");
  await controller.record(id, "finished");
  await settle();
  await restart();
  expect(await controller.open(id)).toBeNull();
  expect(stored().events[0]).toMatchObject({ started_at: first, finished: true });
  expect(stored().events[0].delivered_at).toBeUndefined();
  expect(
    sync.mock.calls.flatMap(([, events]) => events).every((e) => e.delivered_at === undefined)
  ).toBe(true);
});

it("accepts an observed delivery after a clock rollback while other future taps stay inert", async () => {
  await enable();
  const [first, next] = stored().events;
  pending.delete(first.prompt_id);
  jest.setSystemTime(new Date(first.scheduled_at));
  await controller.record(first.prompt_id, "delivered_at", first.scheduled_at);
  jest.setSystemTime(new Date(receipt.server_time));
  await restart();
  expect(await controller.open(first.prompt_id)).toEqual({
    promptId: first.prompt_id,
    questionnaireVersion: first.questionnaire_version
  });
  expect(await controller.open(next.prompt_id)).toBeNull();
  expect(driver.schedule).toHaveBeenCalledTimes(42);
});

it("reports immutable schedule conflicts without retrying the rejected schedule", async () => {
  sync.mockImplementationOnce(async (_, events) => ({
    ...receipt,
    conflicts: [events[0].prompt_id]
  }));
  await enable();
  expect(view.status).toBe("error");
  expect(stored().events[0].dirty).toBe(false);
  const rejected = stored().events[0];
  expect(pending.has(rejected.prompt_id)).toBe(false);
  jest.setSystemTime(new Date(rejected.scheduled_at));
  await controller.record(rejected.prompt_id, "delivered_at", rejected.scheduled_at);
  expect(await controller.open(rejected.prompt_id)).toBeNull();
  await restart();
  expect(sync.mock.calls.slice(1).flatMap(([, batch]) => batch)).toHaveLength(0);
});

it("replays dirty event metadata after offline restart, including an observed delivery only once", async () => {
  sync.mockRejectedValue(new Error("offline"));
  await enable();
  const { deviceId, events } = stored();
  expect(view.status).toBe("syncPending");
  const { prompt_id: id } = events[0];
  pending.delete(id);
  const at = "2026-12-14T08:00:10.000Z";
  jest.setSystemTime(new Date(at));
  await controller.record(id, "delivered_at", at);
  await controller.record(id, "delivered_at", "2026-12-14T08:00:30Z");
  await settle();
  expect(stored().events.every((e) => e.dirty)).toBe(true);
  sync.mockResolvedValue(receipt);
  await restart();
  const [device, batch] = sync.mock.calls[sync.mock.calls.length - 1];
  expect(device).toBe(deviceId);
  expect(batch).toHaveLength(42);
  expect(batch[0]).toEqual({
    prompt_id: id,
    scheduled_at: events[0].scheduled_at,
    window: 1,
    time_zone: zone,
    questionnaire_version: events[0].questionnaire_version,
    delivered_at: at
  });
  expect(stored().events.every((e) => !e.dirty)).toBe(true);
  expect(driver.schedule).toHaveBeenCalledTimes(42);
});

it("never clears a newer event update when an older receipt arrives", async () => {
  let acknowledge!: (value: typeof receipt) => void;
  sync.mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        acknowledge = resolve;
      })
  );
  await enable();
  const first = stored().events[0];
  pending.delete(first.prompt_id);
  jest.setSystemTime(new Date(first.scheduled_at));
  await controller.record(first.prompt_id, "started_at", first.scheduled_at);
  expect(sync).toHaveBeenCalledTimes(1);
  acknowledge(receipt);
  await settle();
  expect(sync).toHaveBeenCalledTimes(2);
  expect(sync.mock.calls[1][1]).toEqual([
    expect.objectContaining({
      prompt_id: first.prompt_id,
      started_at: first.scheduled_at
    })
  ]);
  expect(stored().events.every((e) => !e.dirty)).toBe(true);
});
