import { getStateFromPath } from "@react-navigation/native";
import { act, fireEvent, render } from "@testing-library/react-native";
import * as SecureStore from "expo-secure-store";
import { BackHandler, Dimensions, Linking } from "react-native";
import { apiGet, apiPost, verifyAndSaveOwnerKey } from "../api/client";
import { readOwnerKey } from "../api/ownerKey";
import { readLaunchReminder } from "../reminders/launch";
import { lastReminderId } from "../reminders/notifications";
import AppRouter, { linking } from "./AppRouter";
import { saveStart } from "./startPreference";

jest.mock("expo-secure-store", () => ({
  getItemAsync: jest.fn(),
  setItemAsync: jest.fn()
}));

jest.mock(
  "react-native-safe-area-context",
  () => require("react-native-safe-area-context/jest/mock").default
);
jest.mock("../api/ownerKey", () => ({ readOwnerKey: jest.fn() }));
jest.mock("../api/client", () => ({
  verifyAndSaveOwnerKey: jest.fn(),
  apiGet: jest.fn(),
  apiPost: jest.fn()
}));
jest.mock("../reminders/launch", () => ({ readLaunchReminder: jest.fn() }));
jest.mock("../reminders/notifications", () => ({ lastReminderId: jest.fn() }));
const mockProvider = jest.fn();
jest.mock(
  "../reminders/ReminderProvider",
  () =>
    ({ children, consumedId }: { children: unknown; consumedId?: string }) => {
      mockProvider(consumedId);
      return children;
    }
);
// Leave the real stack, layout, tabs and back action in place. Pages have their own API tests.
jest.mock("../pages/DiaryPage", () => () => null);
jest.mock("../pages/DashboardPage", () => () => null);
jest.mock("../pages/SettingsPage", () => () => null);
const mockHealth = jest.fn(() => null);
jest.mock("../pages/HealthPage", () => () => mockHealth());
jest.mock("../pages/DiaryEntryPage", () => () => null);
jest.mock("../pages/FeaturesPage", () => () => null);
jest.mock("../pages/FeatureDetailPage", () => () => null);
jest.mock("../pages/RequestsPage", () => () => null);
jest.mock("../pages/QuickCapturePage", () => () => {
  const React = require("react");
  const { Pressable, Text } = require("react-native");
  const navigation = require("@react-navigation/native").useNavigation();
  const { params } = require("@react-navigation/native").useRoute();
  const { View } = require("react-native");
  return React.createElement(
    View,
    null,
    params?.promptId &&
      React.createElement(Text, null, params.promptId + " / " + params.questionnaireVersion),
    React.createElement(
      Pressable,
      { onPress: () => navigation.goBack() },
      React.createElement(Text, null, "Cancel check-in")
    ),
    React.createElement(
      Pressable,
      { onPress: () => navigation.push("Settings", { fromCapture: true }) },
      React.createElement(Text, null, "Verify diary access")
    )
  );
});

const read = jest.mocked(SecureStore.getItemAsync);
beforeEach(() => {
  jest.clearAllMocks();
  jest.spyOn(Linking, "getInitialURL").mockResolvedValue(null);
  jest.mocked(readOwnerKey).mockResolvedValue("a".repeat(32));
  jest.mocked(readLaunchReminder).mockResolvedValue({});
  jest.mocked(lastReminderId).mockReturnValue(null);
  read.mockReset().mockResolvedValue(null);
});
afterEach(() => {
  jest.restoreAllMocks();
});

it.each([
  ["diary/one", "DiaryEntry", "one"],
  ["features", "Features", undefined],
  ["features/one", "FeatureDetail", "one"],
  ["features/one/mood-label", "FeatureDetail", "one"],
  ["requests", "Requests", undefined],
  ["dashboard", "Dashboard", undefined],
  ["trends", "Dashboard", undefined],
  ["health", "Health", undefined],
  ["settings", "Settings", undefined],
  ["unknown/path", "NotFound", undefined]
])("opens %s with a safe route back to Diary", (path, name, id) => {
  const routes = getStateFromPath(path!, linking.config)?.routes;
  expect(routes?.map((route) => route.name)).toEqual(["Diary", name]);
  if (id) expect(routes?.[1].params).toEqual({ id });
});

it("preserves the prompt and questionnaire when opened from a reminder", () => {
  const state = getStateFromPath("capture/abc?questionnaireVersion=v1", linking.config);
  expect(state?.routes).toMatchObject([
    { name: "Diary" },
    { name: "QuickCapture", params: { promptId: "abc", questionnaireVersion: "v1" } }
  ]);
});

it("waits for the local preference before showing any tab", async () => {
  let finish!: (value: string) => void;
  read.mockReturnValueOnce(
    new Promise<string>((resolve) => {
      finish = resolve;
    })
  );
  const screen = await render(<AppRouter />);
  expect(screen.queryByRole("tab", { name: "Diary" })).toBeNull();
  await act(async () => finish("Dashboard"));
  expect(await screen.findByRole("tab", { name: "Trends", selected: true })).toBeTruthy();
  expect(screen.getByRole("button", { name: "Check in" })).toBeTruthy();
}, 90000);

it("applies each saved choice on a fresh mount, without changing the current screen", async () => {
  const device = new Map<string, string>();
  read.mockImplementation(async (key) => device.get(key) ?? null);
  jest.mocked(SecureStore.setItemAsync).mockImplementation(async (key, value) => {
    device.set(key, value);
  });
  let screen = await render(<AppRouter />);
  let current = "Diary";
  for (const [name, label] of [
    ["Settings", "Settings"],
    ["Health", "Health"],
    ["Dashboard", "Trends"],
    ["Diary", "Diary"],
    ["QuickCapture", "Check in"]
  ] as const) {
    await saveStart(name);
    expect(screen.getByRole("tab", { name: current, selected: true })).toBeTruthy();
    await screen.unmount();
    screen = await render(<AppRouter />);
    if (name === "QuickCapture") {
      await fireEvent.press(await screen.findByText("Cancel check-in"));
      expect(screen.getByRole("tab", { name: "Diary", selected: true })).toBeTruthy();
    } else {
      expect(await screen.findByRole("tab", { name: label, selected: true })).toBeTruthy();
      expect(screen.getByRole("button", { name: "Check in" })).toBeTruthy();
    }
    current = label;
  }
}, 90000);

it("waits for successful enrollment and then resumes the linked entry", async () => {
  jest.mocked(readOwnerKey).mockResolvedValue(null);
  jest
    .mocked(verifyAndSaveOwnerKey)
    .mockRejectedValueOnce(new Error("Invalid"))
    .mockResolvedValue(undefined);
  read.mockResolvedValue("Health");
  jest.mocked(Linking.getInitialURL).mockResolvedValue("mood-platform://diary/one");
  const screen = await render(<AppRouter />);
  expect(await screen.findByText("Connect your diary")).toBeTruthy();
  expect(screen.queryByRole("tab")).toBeNull();
  expect(screen.queryByRole("header", { name: "Entry" })).toBeNull();
  expect(readLaunchReminder).not.toHaveBeenCalled();
  await fireEvent.changeText(screen.getByLabelText("Owner key"), "b".repeat(32));
  await fireEvent.press(screen.getByText("Verify and save"));
  expect(await screen.findByText("Could not update owner access.")).toBeTruthy();
  expect(mockProvider).not.toHaveBeenCalled();
  await fireEvent.changeText(screen.getByLabelText("Owner key"), "a".repeat(32));
  await fireEvent.press(screen.getByText("Verify and save"));
  expect(await screen.findByRole("header", { name: "Entry" })).toBeTruthy();
  expect(read).not.toHaveBeenCalled();
  expect(mockHealth).not.toHaveBeenCalled();
  await fireEvent.press(screen.getByRole("button", { name: "Back" }));
  expect(screen.getByRole("tab", { name: "Diary", selected: true })).toBeTruthy();
});

it("keeps the latest app link received while enrolling, even on a normal launch", async () => {
  jest.mocked(readOwnerKey).mockResolvedValue(null);
  jest.mocked(verifyAndSaveOwnerKey).mockResolvedValue(undefined);
  const listener = jest.spyOn(Linking, "addEventListener");
  const screen = await render(<AppRouter />);
  const field = await screen.findByLabelText("Owner key");
  const onLink = listener.mock.calls.find(([type]) => type === "url")?.[1];
  await act(async () => {
    onLink?.({ url: "mood-platform://health" });
    onLink?.({ url: "mood-platform:/trends" });
    onLink?.({ url: "exp://localhost:8082" });
  });
  expect(screen.queryByRole("tab")).toBeNull();
  await fireEvent.changeText(field, "a".repeat(32));
  await fireEvent.press(screen.getByText("Verify and save"));
  expect(await screen.findByRole("tab", { name: "Trends", selected: true })).toBeTruthy();
  expect(mockHealth).not.toHaveBeenCalled();
  expect(read).not.toHaveBeenCalled();
});

it("keeps private screens closed when the owner key cannot be read", async () => {
  jest.mocked(readOwnerKey).mockRejectedValueOnce(new Error("Locked"));
  const screen = await render(<AppRouter />);
  expect(await screen.findByText("Unable to read the key on this device.")).toBeTruthy();
  expect(screen.getByLabelText("Owner key")).toBeTruthy();
  expect(mockProvider).not.toHaveBeenCalled();
  expect(read).not.toHaveBeenCalled();
});

it("gives an explicit check-in link priority over an old tap and a saved tab", async () => {
  read.mockResolvedValue("Health");
  jest.mocked(lastReminderId).mockReturnValue("old");
  jest
    .mocked(Linking.getInitialURL)
    .mockResolvedValue("mood-platform://capture/linked?questionnaireVersion=v1");
  const screen = await render(<AppRouter />);
  expect(await screen.findByText("linked / v1")).toBeTruthy();
  expect(mockProvider).toHaveBeenCalledWith("old");
  expect(readLaunchReminder).not.toHaveBeenCalled();
  expect(read).not.toHaveBeenCalled();
  await fireEvent.press(screen.getByText("Cancel check-in"));
  expect(screen.getByRole("tab", { name: "Diary", selected: true })).toBeTruthy();
});

it("opens a scheduled check-in directly, then drops prompt details after Back", async () => {
  read.mockResolvedValue("Health");
  jest.mocked(readLaunchReminder).mockResolvedValue({
    id: "response",
    params: { promptId: "scheduled", questionnaireVersion: "v2" }
  });
  const back = jest.spyOn(BackHandler, "addEventListener");
  const screen = await render(<AppRouter />);
  expect(await screen.findByText("scheduled / v2")).toBeTruthy();
  expect(mockProvider).toHaveBeenCalledWith("response");
  expect(read).not.toHaveBeenCalled();
  expect(mockHealth).not.toHaveBeenCalled();
  expect(apiGet).not.toHaveBeenCalled();
  expect(apiPost).not.toHaveBeenCalled();
  const hardwareBack = back.mock.calls.find(([event]) => event === "hardwareBackPress")?.[1];
  await act(async () => {
    expect(hardwareBack?.({ type: "hardwareBackPress", timeStamp: 1 })).toBe(true);
  });
  expect(screen.getByRole("tab", { name: "Diary", selected: true })).toBeTruthy();
  await fireEvent.press(screen.getByRole("button", { name: "Check in" }));
  expect(screen.getByText("Cancel check-in")).toBeTruthy();
  expect(screen.queryByText("scheduled / v2")).toBeNull();
});

it("ignores a stale reminder and opens the selected tab", async () => {
  jest.mocked(readLaunchReminder).mockResolvedValue({ id: "expired" });
  read.mockResolvedValue("Settings");
  const screen = await render(<AppRouter />);
  expect(await screen.findByRole("tab", { name: "Settings", selected: true })).toBeTruthy();
  expect(mockProvider).toHaveBeenCalledWith("expired");
});

it.each([null, "Requests", "Features", "{bad", "DiaryEntry"])(
  "opens Diary for a missing or unsupported start value %p",
  async (value) => {
    read.mockResolvedValue(value);
    const screen = await render(<AppRouter />);
    expect(await screen.findByRole("tab", { name: "Diary", selected: true })).toBeTruthy();
    expect(apiGet).not.toHaveBeenCalled();
    expect(apiPost).not.toHaveBeenCalled();
  }
);

it("opens Diary when storage is unavailable", async () => {
  read.mockRejectedValueOnce(new Error("Locked"));
  const screen = await render(<AppRouter />);
  expect(await screen.findByRole("tab", { name: "Diary", selected: true })).toBeTruthy();
});

it("starts on Diary and returns to the selected tab after a check-in on a narrow phone", async () => {
  const window = Dimensions.get("window");
  try {
    Dimensions.set({ window: { ...window, width: 320, fontScale: 1.5 } });
    const screen = await render(<AppRouter />);
    expect(await screen.findByRole("tab", { name: "Diary", selected: true })).toBeTruthy();
    for (const label of ["Diary", "Trends", "Health", "Settings", "Diary"]) {
      await fireEvent.press(screen.getByRole("tab", { name: label }));
      expect(screen.getAllByRole("tab")).toHaveLength(4);
      expect(screen.getByRole("tab", { name: label, selected: true })).toBeTruthy();
      expect(screen.getByRole("header", { name: label })).toBeTruthy();
      await fireEvent.press(screen.getByRole("button", { name: "Check in" }));
      if (label === "Settings") {
        await fireEvent.press(screen.getByText("Verify diary access"));
        expect(screen.queryByRole("tab")).toBeNull();
        await fireEvent.press(screen.getByRole("button", { name: "Back" }));
      }
      await fireEvent.press(screen.getByText("Cancel check-in"));
      expect(screen.getByRole("tab", { name: label, selected: true })).toBeTruthy();
    }
  } finally {
    Dimensions.set({ window });
  }
}, 90000);
