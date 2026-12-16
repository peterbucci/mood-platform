import { act, render } from "@testing-library/react-native";
import { isRunningInExpoGo } from "expo";
import { AppState, Platform } from "react-native";

import { ReminderController } from "./controller";
import { readLaunchReminder } from "./launch";
import type { Reminder, ReminderParams } from "./model";
import { notificationDriver, observeReminders } from "./notifications";
import ReminderProvider from "./ReminderProvider";
import { defaultPreferences } from "./schedule";
import { readReminders } from "./storage";

jest.mock("./controller", () => ({ ReminderController: jest.fn() }));
jest.mock("./storage", () => ({ readReminders: jest.fn() }));
jest.mock("expo", () => ({ isRunningInExpoGo: jest.fn() }));
jest.mock(
  "expo-notifications",
  () => ({
    AndroidImportance: { DEFAULT: 5, NONE: 2 },
    AndroidNotificationVisibility: { PRIVATE: 2 },
    SchedulableTriggerInputTypes: { DATE: "date" },
    DEFAULT_ACTION_IDENTIFIER: "open",
    setNotificationChannelAsync: jest.fn(),
    getNotificationChannelAsync: jest.fn(),
    getPermissionsAsync: jest.fn(),
    requestPermissionsAsync: jest.fn(),
    scheduleNotificationAsync: jest.fn(),
    cancelScheduledNotificationAsync: jest.fn(),
    getAllScheduledNotificationsAsync: jest.fn(),
    setNotificationHandler: jest.fn(),
    addNotificationReceivedListener: jest.fn(),
    addNotificationResponseReceivedListener: jest.fn(),
    getLastNotificationResponse: jest.fn(),
    clearLastNotificationResponse: jest.fn()
  }),
  { virtual: true }
);

const native = jest.requireMock("expo-notifications");
const identifier = "mood-check-in-example";
const date = Date.parse("2026-12-15T15:30:00Z");
const notification = { date, request: { identifier } };
const response = { notification, actionIdentifier: "open" };
const params = { promptId: "example", questionnaireVersion: "original" };

beforeEach(() => {
  jest.resetAllMocks();
  jest.replaceProperty(Platform, "OS", "android");
});
afterEach(() => {
  jest.restoreAllMocks();
});

it("only requests permission on explicit opt-in, after setting up a private channel", async () => {
  native.getPermissionsAsync.mockResolvedValue({ granted: false, canAskAgain: true });
  native.requestPermissionsAsync.mockResolvedValue({ granted: true });
  expect(await notificationDriver.authorized(false)).toBe(false);
  expect(native.requestPermissionsAsync).not.toHaveBeenCalled();
  expect(await notificationDriver.authorized(true)).toBe(true);
  expect(native.setNotificationChannelAsync).toHaveBeenCalledWith("check-ins", {
    name: "Check-ins",
    importance: native.AndroidImportance.DEFAULT,
    lockscreenVisibility: native.AndroidNotificationVisibility.PRIVATE
  });
  expect(native.setNotificationChannelAsync.mock.invocationCallOrder[1]).toBeLessThan(
    native.requestPermissionsAsync.mock.invocationCallOrder[0]
  );
  expect(native.requestPermissionsAsync).toHaveBeenCalledWith({ android: {} });
  native.setNotificationChannelAsync.mockResolvedValue({
    importance: native.AndroidImportance.NONE
  });
  expect(await notificationDriver.authorized(true)).toBe(false);
  expect(native.requestPermissionsAsync).toHaveBeenCalledTimes(1);
});

it.each([
  [5, true],
  [2, false]
] as const)(
  "checks the same channel if Android rejects setup but the channel exists (importance %i)",
  async (importance, allowed) => {
    native.setNotificationChannelAsync.mockRejectedValue(new Error("native details"));
    native.getNotificationChannelAsync.mockResolvedValue({ importance });
    native.getPermissionsAsync.mockResolvedValue({ granted: true });
    expect(await notificationDriver.authorized(true)).toBe(allowed);
    expect(native.getNotificationChannelAsync).toHaveBeenCalledWith("check-ins");
    expect(native.requestPermissionsAsync).not.toHaveBeenCalled();
  }
);

it("asks for permission in Expo Go even if both Android channel calls fail", async () => {
  jest.mocked(isRunningInExpoGo).mockReturnValue(true);
  native.setNotificationChannelAsync.mockRejectedValue(new Error("NullPointerException"));
  native.getNotificationChannelAsync.mockRejectedValue(new Error("NullPointerException"));
  native.getPermissionsAsync.mockResolvedValue({ granted: false, canAskAgain: true });
  native.requestPermissionsAsync.mockResolvedValue({ granted: true });
  expect(await notificationDriver.authorized(false)).toBe(false);
  expect(native.requestPermissionsAsync).not.toHaveBeenCalled();
  expect(await notificationDriver.authorized(true)).toBe(true);
  expect(native.requestPermissionsAsync).toHaveBeenCalledTimes(1);
  native.getPermissionsAsync.mockResolvedValue({ granted: false, canAskAgain: false });
  expect(await notificationDriver.authorized(true)).toBe(false);
  expect(native.requestPermissionsAsync).toHaveBeenCalledTimes(1);
});

it("stops before asking for access if a standalone Android app cannot create a channel", async () => {
  native.setNotificationChannelAsync.mockRejectedValue(new Error("native details"));
  native.getNotificationChannelAsync.mockResolvedValue(null);
  await expect(notificationDriver.authorized(true)).rejects.toMatchObject({ step: "channel" });
  expect(native.requestPermissionsAsync).not.toHaveBeenCalled();
});

it("checks access again after an interrupted prompt without prompting twice", async () => {
  native.getPermissionsAsync
    .mockResolvedValueOnce({ granted: false, canAskAgain: true })
    .mockResolvedValueOnce({ granted: true });
  native.requestPermissionsAsync.mockRejectedValue(new Error("native details"));
  expect(await notificationDriver.authorized(true)).toBe(true);
  expect(native.requestPermissionsAsync).toHaveBeenCalledTimes(1);
});

it("schedules a neutral one-shot reminder and isolates other notifications", async () => {
  await notificationDriver.schedule({
    prompt_id: "example",
    questionnaire_version: "v1",
    time_zone: "America/New_York",
    window: 1,
    day: "2026-12-15",
    scheduled_at: new Date(date).toISOString(),
    armed: false,
    dirty: true
  });
  expect(native.scheduleNotificationAsync).toHaveBeenCalledWith({
    identifier,
    content: { title: "A quick reminder", body: "Take a moment when you’re ready." },
    trigger: { type: "date", date: new Date(date), channelId: "check-ins" }
  });
  native.getAllScheduledNotificationsAsync.mockResolvedValue([
    { identifier },
    { identifier: "other" }
  ]);
  expect(await notificationDriver.pending()).toEqual(["example"]);
  await notificationDriver.cancel("example");
  expect(native.cancelScheduledNotificationAsync).toHaveBeenCalledWith(identifier);
});

describe("launch reminder", () => {
  const event: Reminder = {
    prompt_id: "example",
    questionnaire_version: "original",
    time_zone: "UTC",
    window: 1,
    day: "2026-12-15",
    scheduled_at: new Date(date).toISOString(),
    armed: true,
    dirty: false
  };
  const snapshot = {
    deviceId: "device",
    preferences: { ...defaultPreferences("seed"), enabled: true },
    events: [event]
  };

  beforeEach(() => {
    jest.spyOn(Date, "now").mockReturnValue(date);
    native.getLastNotificationResponse.mockReturnValue(response);
    jest.mocked(readReminders).mockResolvedValue(snapshot);
  });

  it("uses the original questionnaire without consuming the tap or starting reminders", async () => {
    expect(await readLaunchReminder()).toEqual({ id: "example", params });
    expect(native.clearLastNotificationResponse).not.toHaveBeenCalled();
    expect(native.getPermissionsAsync).not.toHaveBeenCalled();
    expect(ReminderController).not.toHaveBeenCalled();
    expect(event.started_at).toBeUndefined();
    expect(event.delivered_at).toBeUndefined();
  });

  it.each([
    null,
    { ...response, actionIdentifier: "other" },
    { ...response, notification: { request: { identifier: "other" } } },
    { ...response, notification: { request: { identifier: "mood-check-in-" } } }
  ])("skips protected storage for an unrelated or missing tap %p", async (tap) => {
    native.getLastNotificationResponse.mockReturnValue(tap);
    expect(await readLaunchReminder()).toEqual({});
    expect(readReminders).not.toHaveBeenCalled();
  });

  it("skips protected storage if native notifications are unavailable", async () => {
    native.getLastNotificationResponse.mockImplementation(() => {
      throw new Error("unavailable");
    });
    expect(await readLaunchReminder()).toEqual({});
    expect(readReminders).not.toHaveBeenCalled();
  });

  it("skips native notifications and protected storage on web", async () => {
    jest.replaceProperty(Platform, "OS", "web");
    expect(await readLaunchReminder()).toEqual({});
    expect(native.getLastNotificationResponse).not.toHaveBeenCalled();
    expect(readReminders).not.toHaveBeenCalled();
  });

  it.each([
    { prompt_id: "different" },
    { armed: false },
    { cancelled_at: event.scheduled_at },
    { finished: true },
    { scheduled_at: "2026-12-16T15:30:00Z" },
    { scheduled_at: "2026-11-01T15:30:00Z" }
  ])("suppresses a replay of an ineligible tap for %p", async (changes) => {
    jest
      .mocked(readReminders)
      .mockResolvedValue({ ...snapshot, events: [{ ...event, ...changes }] });
    expect(await readLaunchReminder()).toEqual({ id: "example" });
  });

  it.each([null, { ...snapshot, preferences: defaultPreferences("seed") }])(
    "suppresses replays for absent or disabled schedules %#",
    async (schedule) => {
      jest.mocked(readReminders).mockResolvedValue(schedule);
      expect(await readLaunchReminder()).toEqual({ id: "example" });
    }
  );

  it("suppresses replays if the schedule is unreadable", async () => {
    jest.mocked(readReminders).mockRejectedValue(new Error("unavailable"));
    expect(await readLaunchReminder()).toEqual({ id: "example" });
  });

  it("recognizes observed delivery even if the clock moved back", async () => {
    jest.mocked(Date.now).mockReturnValue(date - 1000);
    jest.mocked(readReminders).mockResolvedValue({
      ...snapshot,
      events: [{ ...event, delivered_at: event.scheduled_at }]
    });
    expect(await readLaunchReminder()).toEqual({ id: "example", params });
  });
});

function mockController(result: ReminderParams) {
  jest.spyOn(AppState, "addEventListener").mockReturnValue({ remove: jest.fn() });
  const remove = jest.fn();
  native.addNotificationReceivedListener.mockReturnValue({ remove });
  native.addNotificationResponseReceivedListener.mockReturnValue({ remove });
  native.getLastNotificationResponse.mockReturnValue(response);
  const controller = {
    open: jest.fn().mockResolvedValue(result),
    record: jest.fn(),
    resume: jest.fn(),
    pause: jest.fn()
  };
  jest
    .mocked(ReminderController)
    .mockImplementation(() => controller as unknown as ReminderController);
  return { controller, remove };
}

it("leaves a pending tap for the next listener when the first unmounts immediately", async () => {
  mockController(params);
  const discarded = jest.fn();
  const active = jest.fn();
  const unsubscribe = observeReminders(discarded, jest.fn());
  const stale = native.addNotificationResponseReceivedListener.mock.calls[0][0];
  unsubscribe();
  const stop = observeReminders(active, jest.fn());
  stale(response);
  await Promise.resolve();
  expect(discarded).not.toHaveBeenCalled();
  expect(active).toHaveBeenCalledWith("example");
  expect(native.clearLastNotificationResponse).toHaveBeenCalledTimes(1);
  stop();
});

it("acknowledges a consumed tap only when ready and preserves a newer tap until handled", async () => {
  const next = { ...params, promptId: "next" };
  const { controller } = mockController(next);
  const navigate = jest.fn();
  const provider = (ready: boolean) => (
    <ReminderProvider ready={ready} consumedId="example" open={navigate}>
      {null}
    </ReminderProvider>
  );
  const screen = await render(provider(false));
  expect(native.clearLastNotificationResponse).not.toHaveBeenCalled();
  await screen.rerender(provider(true));
  expect(native.clearLastNotificationResponse).toHaveBeenCalledTimes(1);
  expect(controller.open).not.toHaveBeenCalled();

  const tapped = native.addNotificationResponseReceivedListener.mock.calls[0][0];
  const newer = { ...response, notification: { request: { identifier: "mood-check-in-next" } } };
  native.getLastNotificationResponse.mockReturnValue(newer);
  await act(async () => tapped(response));
  expect(native.clearLastNotificationResponse).toHaveBeenCalledTimes(1);
  await act(async () => tapped(newer));
  expect(native.clearLastNotificationResponse).toHaveBeenCalledTimes(2);
  expect(controller.open).toHaveBeenCalledTimes(1);
  expect(controller.open).toHaveBeenCalledWith("next");
  expect(navigate).toHaveBeenCalledWith(next);
  await screen.unmount();
});

it("opens one draft for a launch plus repeated taps and never infers delivery from a tap", async () => {
  const { controller, remove } = mockController(params);
  const navigate = jest.fn();
  const screen = await render(
    <ReminderProvider ready open={navigate}>
      {null}
    </ReminderProvider>
  );
  const tapped = native.addNotificationResponseReceivedListener.mock.calls[0][0];
  const received = native.addNotificationReceivedListener.mock.calls[0][0];
  await act(async () => {
    tapped(response);
    tapped({ ...response, notification: { request: { identifier: "unrelated" } } });
    received({ ...notification, date: 0 });
    received({ ...notification, request: { identifier: "other" } });
  });
  expect(navigate).toHaveBeenCalledTimes(1);
  expect(navigate).toHaveBeenCalledWith(params);
  expect(controller.record).not.toHaveBeenCalled();
  received(notification);
  expect(controller.record).toHaveBeenCalledWith(
    "example",
    "delivered_at",
    new Date(date).toISOString()
  );
  await screen.unmount();
  expect(remove).toHaveBeenCalledTimes(2);
  expect(controller.pause).toHaveBeenCalled();
});
