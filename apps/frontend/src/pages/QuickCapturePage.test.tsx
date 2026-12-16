import { act, fireEvent, render, userEvent, waitFor } from "@testing-library/react-native";
import { randomUUID } from "expo-crypto";
import * as SecureStore from "expo-secure-store";
import { AppState, Dimensions } from "react-native";

import { apiPost } from "../api/client";
import { createApiError } from "../api/errors";
import { readOwnerKey } from "../api/ownerKey";
import Header from "../components/layout/Header";
import { PendingCheckInsProvider } from "../hooks/usePendingCheckIns";
import { ReminderContext } from "../hooks/useReminders";
import { currentQuestionnaire } from "../utils/questionnaire";
import QuickCapturePage from "./QuickCapturePage";

const mockNavigate = jest.fn();
jest.mock("../api/client");
jest.mock("expo-crypto", () => ({
  randomUUID: jest.fn(),
  CryptoDigestAlgorithm: { SHA256: "sha256" },
  digestStringAsync: async () => "b".repeat(64)
}));
jest.mock("../api/ownerKey", () => ({ readOwnerKey: jest.fn() }));
jest.mock("expo-secure-store", () => ({
  getItemAsync: jest.fn(),
  setItemAsync: jest.fn(),
  deleteItemAsync: jest.fn()
}));
jest.mock("@react-navigation/native", () => ({
  useFocusEffect: (effect: () => void) => require("react").useEffect(effect, [effect]),
  useNavigation: () => ({ navigate: mockNavigate })
}));
jest.mock("react-native-safe-area-context", () => ({ SafeAreaView: require("react-native").View }));

const post = jest.mocked(apiPost);
const initialAppState = AppState.currentState;
const clientId = "112af780-37fa-4124-b1ad-64a273d21a84";
const promptId = "dc050094-4b53-4721-a665-0d5a8b8f9b0e";
const reminders = {
  status: "ready" as const,
  preferences: null,
  apply: jest.fn(),
  ownerChanged: jest.fn(),
  started: jest.fn(),
  finished: jest.fn()
};

async function renderPage(id?: string, nativeQueue = false) {
  const navigation = { push: jest.fn(), replace: jest.fn(), canGoBack: () => false };
  const route = {
    key: "capture",
    name: "QuickCapture" as const,
    params: id ? { promptId: id } : undefined
  };
  const page = (
    <ReminderContext.Provider value={reminders}>
      <QuickCapturePage route={route} navigation={navigation as never} />
    </ReminderContext.Provider>
  );
  return {
    ...(await render(
      nativeQueue ? <PendingCheckInsProvider>{page}</PendingCheckInsProvider> : page
    )),
    navigation
  };
}

beforeEach(() => {
  jest.resetAllMocks();
  jest.mocked(randomUUID).mockReturnValue(clientId);
});

afterEach(() => {
  AppState.currentState = initialAppState;
  jest.restoreAllMocks();
  jest.useRealTimers();
});

function mockDevice() {
  const device = new Map<string, string>();
  AppState.currentState = "active";
  jest.spyOn(AppState, "addEventListener").mockReturnValue({ remove: jest.fn() });
  jest.mocked(readOwnerKey).mockResolvedValue("synthetic-access");
  jest.mocked(SecureStore.getItemAsync).mockImplementation(async (key) => device.get(key) ?? null);
  jest.mocked(SecureStore.setItemAsync).mockImplementation(async (key, value) => {
    device.set(key, value);
  });
  jest.mocked(SecureStore.deleteItemAsync).mockImplementation(async (key) => {
    device.delete(key);
  });
  return device;
}

it("confirms protected local capture first and shows a sent receipt only after native sync", async () => {
  jest.useFakeTimers();
  const device = mockDevice();
  post.mockRejectedValueOnce(new Error("Airplane mode")).mockResolvedValueOnce({
    id: "received",
    client_event_id: clientId
  });
  const screen = await renderPage(undefined, true);
  await fireEvent.press(screen.getByLabelText("Energy, 4 of 7, Moderate energy"));
  await fireEvent.press(screen.getByText("Save check-in"));
  expect(screen.getByText(/Saved on this device/)).toBeTruthy();
  expect(screen.queryByText("View entry")).toBeNull();
  expect(device.size).toBeGreaterThan(0);
  await act(async () => {
    await jest.advanceTimersByTimeAsync(1);
  });
  expect(post).toHaveBeenCalledTimes(1);
  expect(screen.queryByText("Saved to your diary")).toBeNull();
  await act(async () => {
    await jest.advanceTimersByTimeAsync(2_100);
  });
  expect(post.mock.calls[1][1]).toEqual(post.mock.calls[0][1]);
  expect(screen.getByText("Saved to your diary")).toBeTruthy();
  expect(reminders.started).not.toHaveBeenCalled();
  expect(reminders.finished).not.toHaveBeenCalled();
  expect(device.size).toBe(0);
  await fireEvent.press(screen.getByText("View entry"));
  expect(screen.navigation.replace).toHaveBeenCalledWith("DiaryEntry", { id: "received" });
  await screen.unmount();
});

it("finishes an offline prompt only after the protected queue accepts it", async () => {
  jest.useFakeTimers();
  mockDevice();
  jest.mocked(SecureStore.setItemAsync).mockRejectedValueOnce(new Error("Device locked"));
  const screen = await renderPage(promptId, true);
  for (const { title, anchors } of currentQuestionnaire().questions) {
    await fireEvent.press(screen.getByLabelText(`${title}, 4 of 7, ${anchors[3]}`));
  }
  await fireEvent.press(screen.getByText("Save check-in"));
  expect(screen.getByText(/Could not confirm protected storage/)).toBeTruthy();
  expect(reminders.finished).not.toHaveBeenCalled();
  await fireEvent.press(screen.getByText("Retry save"));
  expect(screen.getByText(/Saved on this device/)).toBeTruthy();
  expect(reminders.started).toHaveBeenCalledTimes(1);
  expect(reminders.finished).toHaveBeenCalledTimes(1);
  expect(reminders.finished).toHaveBeenCalledWith(promptId);
  expect(post).not.toHaveBeenCalled();
});

it("opens Quick Capture directly from the header", async () => {
  const screen = await render(<Header title="Diary" />);
  await fireEvent.press(screen.getByText("Check in"));
  expect(mockNavigate).toHaveBeenCalledWith("QuickCapture");
});

it("opens help without starting a reminder and shows the selected rating's meaning", async () => {
  jest
    .spyOn(Dimensions, "get")
    .mockReturnValue({ width: 320, height: 640, scale: 2, fontScale: 1 });
  const screen = await renderPage(promptId);
  const { title, hint, anchors } = currentQuestionnaire().questions[1];
  const help = () => screen.getByRole("button", { name: `Explain ${title}` });
  expect(screen.queryByText(hint)).toBeNull();
  expect(help()).toHaveProp("accessibilityState", expect.objectContaining({ expanded: false }));
  await fireEvent.press(help());
  expect(help()).toHaveProp("accessibilityState", expect.objectContaining({ expanded: true }));
  expect(screen.getByText(hint)).toBeTruthy();
  expect(reminders.started).not.toHaveBeenCalled();
  const choice = () => screen.getByLabelText(`${title}, 6 of 7, ${anchors[5]}`);
  expect(screen.queryByText(anchors[5])).toBeNull();
  await fireEvent.press(choice());
  await fireEvent.press(help());
  expect(screen.queryByText(hint)).toBeNull();
  expect(screen.getByText(anchors[5])).toBeTruthy();
  expect(choice()).toBeChecked();
  await fireEvent.press(choice());
  expect(choice()).not.toBeChecked();
  expect(screen.queryByText(anchors[5])).toBeNull();
  expect(reminders.started).toHaveBeenCalledTimes(1);
  expect(post).not.toHaveBeenCalled();
});

it("lists every meaning alongside its number on a small screen with large text", async () => {
  jest
    .spyOn(Dimensions, "get")
    .mockReturnValue({ width: 320, height: 640, scale: 2, fontScale: 2 });
  const screen = await renderPage();
  for (const { anchors } of currentQuestionnaire().questions) {
    for (const anchor of anchors) expect(screen.getByText(anchor)).toBeTruthy();
  }
  await fireEvent.press(screen.getByRole("button", { name: "Cancel" }));
  expect(screen.navigation.replace).toHaveBeenCalledWith("Diary");
  expect(post).not.toHaveBeenCalled();
});

it("keeps an optional note when details are closed and reopened", async () => {
  const screen = await renderPage();
  const details = () => screen.getByLabelText("Optional details");
  await fireEvent.press(details());
  await fireEvent.changeText(screen.getByLabelText("Notes"), "Synthetic note");
  await fireEvent.press(details());
  expect(screen.queryByLabelText("Notes")).toBeNull();
  expect(screen.getByRole("button", { name: "Save check-in" })).toBeEnabled();
  await fireEvent.press(details());
  expect(screen.getByLabelText("Notes")).toHaveDisplayValue("Synthetic note");
});

it("exposes all 28 focusable radio options, with no defaults or wearable setup", async () => {
  const screen = await renderPage();
  expect(screen.queryByLabelText("Notes")).toBeNull();
  expect(screen.getByText("0 of 4 answered")).toBeTruthy();
  for (const { title, question, anchors } of currentQuestionnaire().questions) {
    expect(screen.getByText(question)).toBeTruthy();
    for (const i of [0, 3, 6]) expect(screen.getByText(anchors[i])).toBeTruthy();
    anchors.forEach((anchor, i) => {
      const choice = screen.getByRole("radio", { name: `${title}, ${i + 1} of 7, ${anchor}` });
      expect(choice).not.toBeChecked();
      expect(choice).toHaveProp("focusable", true);
    });
  }
  expect(screen.getByRole("button", { name: "Save check-in" })).toBeDisabled();
  expect(post).not.toHaveBeenCalled();
});

it("starts at the first choice, retains the exact payload on retry and links to the saved entry", async () => {
  jest.useFakeTimers();
  jest.setSystemTime(new Date("2026-05-03T08:00:00Z"));
  post.mockRejectedValueOnce(new Error("Connection lost")).mockResolvedValueOnce({ id: "saved" });
  const screen = await renderPage();
  jest.setSystemTime(new Date("2026-05-03T08:05:00Z"));
  const label = "Energy, 4 of 7, Moderate energy";
  await fireEvent.press(screen.getByLabelText(label));
  expect(screen.getByLabelText(label)).toBeChecked();
  await fireEvent.press(screen.getByLabelText("Optional details"));
  await fireEvent.press(screen.getByLabelText("Emotions, Happy"));
  await fireEvent.press(screen.getByLabelText("Emotions, Tired"));
  await fireEvent.press(screen.getByLabelText("Activity, rest"));
  await fireEvent.changeText(screen.getByLabelText("Notes"), "Synthetic entry");
  jest.setSystemTime(new Date("2026-05-03T08:05:12Z"));
  await fireEvent.press(screen.getByText("Save check-in"));
  expect(post).toHaveBeenCalledWith(
    "/diary",
    {
      questionnaire_version: "v1",
      client_event_id: clientId,
      source: "personal",
      prompt_id: null,
      observed_at: "2026-05-03T08:05:00.000Z",
      answered_at: "2026-05-03T08:05:12.000Z",
      time_zone: Intl.DateTimeFormat().resolvedOptions().timeZone,
      pleasantness: null,
      activation: null,
      energy: 4,
      stress: null,
      emotions: ["Happy", "Tired"],
      note: "Synthetic entry",
      activity: "rest",
      social: null,
      location: null
    },
    expect.anything()
  );
  await waitFor(() => expect(screen.getByText("Retry save")).toBeTruthy());
  expect(screen.getByLabelText("Notes")).toHaveDisplayValue("Synthetic entry");
  jest.setSystemTime(new Date("2026-05-03T08:06:00Z"));
  await fireEvent.press(screen.getByText("Retry save"));
  expect(post.mock.calls[1][1]).toEqual(post.mock.calls[0][1]);
  expect(randomUUID).toHaveBeenCalledTimes(1);
  await fireEvent.press(await screen.findByText("View entry"));
  expect(screen.navigation.replace).toHaveBeenCalledWith("DiaryEntry", { id: "saved" });
});

it("preserves the submitted draft while directing an unenrolled owner to Settings", async () => {
  post.mockRejectedValueOnce(createApiError({ message: "Key required", status: 401 }));
  const screen = await renderPage();
  const label = "Energy, 4 of 7, Moderate energy";
  await fireEvent.press(screen.getByLabelText(label));
  await fireEvent.press(screen.getByText("Save check-in"));
  await fireEvent.press(await screen.findByText("Open Settings"));
  expect(screen.navigation.push).toHaveBeenCalledWith("Settings", { fromCapture: true });
  expect(screen.getByLabelText(label)).toBeChecked();
  expect(screen.getByText("Retry save")).toBeTruthy();
});

it("requires all four prompt ratings and blocks duplicate taps while saving", async () => {
  const save = Promise.withResolvers<{ id: string }>();
  post.mockReturnValueOnce(save.promise);
  const screen = await renderPage(promptId);
  expect(reminders.started).not.toHaveBeenCalled();
  await fireEvent.press(screen.getByLabelText("Pleasantness, 1 of 7, Extremely unpleasant"));
  expect(reminders.started).toHaveBeenCalledWith(promptId, expect.any(String));
  await fireEvent.press(
    screen.getByLabelText("Emotional activation, 7 of 7, Very high activation")
  );
  await fireEvent.press(screen.getByLabelText("Energy, 2 of 7, Very little energy"));
  expect(screen.getByRole("button", { name: "Save check-in" })).toBeDisabled();
  expect(post).not.toHaveBeenCalled();
  await fireEvent.press(screen.getByLabelText("Stress, 4 of 7, Moderate stress"));
  await userEvent.press(screen.getByText("Save check-in"));
  const pending = screen.getByRole("button", { name: "Save check-in..." });
  expect(pending).toBeDisabled();
  await fireEvent.press(pending);
  expect(reminders.started).toHaveBeenCalledTimes(1);
  expect(reminders.finished).not.toHaveBeenCalled();
  expect(post).toHaveBeenCalledTimes(1);
  expect(post).toHaveBeenCalledWith(
    "/diary",
    expect.objectContaining({
      prompt_id: promptId,
      source: "prompt",
      observed_at: reminders.started.mock.calls[0][1],
      pleasantness: 1,
      activation: 7,
      energy: 2,
      stress: 4
    }),
    expect.anything()
  );
  await act(() => save.resolve({ id: "saved" }));
  expect(await screen.findByText("Saved to your diary")).toBeTruthy();
  expect(reminders.finished).toHaveBeenCalledTimes(1);
  expect(reminders.finished).toHaveBeenCalledWith(promptId);
});

it("skips without transmitting any draft ratings", async () => {
  post.mockResolvedValueOnce(undefined);
  const screen = await renderPage(promptId);
  await fireEvent.press(screen.getByLabelText("Stress, 4 of 7, Moderate stress"));
  await fireEvent.press(screen.getByText("Skip prompt"));
  expect(await screen.findByText("Prompt skipped")).toBeTruthy();
  expect(post).toHaveBeenCalledTimes(1);
  expect(post).toHaveBeenCalledWith(
    `/diary/prompts/${promptId}/skip`,
    undefined,
    expect.anything()
  );
  expect(randomUUID).not.toHaveBeenCalled();
  expect(reminders.started).toHaveBeenCalledTimes(1);
  expect(reminders.finished).toHaveBeenCalledWith(promptId);
});

it("retries an unanswered skip without inventing a start or finishing early", async () => {
  post.mockRejectedValueOnce(new Error("Offline")).mockResolvedValueOnce(undefined);
  const screen = await renderPage(promptId);
  await fireEvent.press(screen.getByText("Skip prompt"));
  const retry = await screen.findByText("Retry skip");
  expect(reminders.finished).not.toHaveBeenCalled();
  await fireEvent.press(retry);
  expect(await screen.findByText("Prompt skipped")).toBeTruthy();
  expect(reminders.started).not.toHaveBeenCalled();
  expect(reminders.finished).toHaveBeenCalledTimes(1);
  expect(reminders.finished).toHaveBeenCalledWith(promptId);
  expect(post.mock.calls.map(([path, payload]) => [path, payload])).toEqual([
    [`/diary/prompts/${promptId}/skip`, undefined],
    [`/diary/prompts/${promptId}/skip`, undefined]
  ]);
});
