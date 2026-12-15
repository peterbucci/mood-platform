import { act, render } from "@testing-library/react-native";
import { isRunningInExpoGo } from "expo";
import { Platform } from "react-native";

import { ReminderController } from "./controller";
import { notificationDriver } from "./notifications";
import ReminderProvider from "./ReminderProvider";

jest.mock("./controller", () => ({ ReminderController: jest.fn() }));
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

it("opens one draft for a launch plus repeated taps and never infers delivery from a tap", async () => {
  const remove = jest.fn();
  native.addNotificationReceivedListener.mockReturnValue({ remove });
  native.addNotificationResponseReceivedListener.mockReturnValue({ remove });
  const response = { notification, actionIdentifier: "open" };
  native.getLastNotificationResponse.mockReturnValue(response);
  const params = { promptId: "example", questionnaireVersion: "v1" };
  const controller = {
    open: jest.fn().mockResolvedValue(params),
    record: jest.fn(),
    resume: jest.fn(),
    pause: jest.fn()
  };
  jest
    .mocked(ReminderController)
    .mockImplementation(() => controller as unknown as ReminderController);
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
