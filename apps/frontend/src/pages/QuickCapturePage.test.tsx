import { fireEvent, render, waitFor } from "@testing-library/react-native";
import { randomUUID } from "expo-crypto";

import { apiPost } from "../api/client";
import { createApiError } from "../api/errors";
import Header from "../components/layout/Header";
import { questions } from "../utils/questionnaire";
import QuickCapturePage from "./QuickCapturePage";

const mockNavigate = jest.fn();
jest.mock("../api/client");
jest.mock("expo-crypto", () => ({ randomUUID: jest.fn() }));
jest.mock("@react-navigation/native", () => ({
  useFocusEffect: (effect: () => void) => require("react").useEffect(effect, [effect]),
  useNavigation: () => ({ navigate: mockNavigate })
}));
jest.mock("react-native-safe-area-context", () => ({ SafeAreaView: require("react-native").View }));

const post = jest.mocked(apiPost);
const clientId = "112af780-37fa-4124-b1ad-64a273d21a84";
const promptId = "dc050094-4b53-4721-a665-0d5a8b8f9b0e";

function renderPage(id?: string) {
  const navigation = { push: jest.fn(), replace: jest.fn(), canGoBack: () => false };
  const route = {
    key: "capture",
    name: "QuickCapture" as const,
    params: id ? { promptId: id } : undefined
  };
  return {
    ...render(<QuickCapturePage route={route} navigation={navigation as never} />),
    navigation
  };
}

beforeEach(() => {
  jest.resetAllMocks();
  jest.mocked(randomUUID).mockReturnValue(clientId);
});

afterEach(() => {
  jest.useRealTimers();
});

it("opens Quick Capture directly from the header", () => {
  const screen = render(<Header />);
  fireEvent.press(screen.getByText("Check in"));
  expect(mockNavigate).toHaveBeenCalledWith("QuickCapture");
});

it("exposes all 28 focusable radio options, with no defaults or wearable setup", () => {
  const screen = renderPage();
  expect(screen.queryByLabelText("Notes")).toBeNull();
  expect(screen.getByText("0 of 4 answered")).toBeTruthy();
  for (const { title, question, anchors } of questions) {
    expect(screen.getByText(question)).toBeTruthy();
    for (const i of [0, 3, 6]) expect(screen.getByText(anchors[i])).toBeTruthy();
    anchors.forEach((anchor, i) => {
      const choice = screen.getByRole("radio", { name: `${title}, ${i + 1} of 7, ${anchor}` });
      expect(choice.props.accessibilityState.checked).toBe(false);
      expect(choice.props.focusable).toBe(true);
    });
  }
  fireEvent.press(screen.getByText("Save check-in"));
  expect(post).not.toHaveBeenCalled();
});

it("starts at the first choice, retains the exact payload on retry and links to the saved entry", async () => {
  jest.useFakeTimers();
  jest.setSystemTime(new Date("2026-05-03T08:00:00Z"));
  post.mockRejectedValueOnce(new Error("Connection lost")).mockResolvedValueOnce({ id: "saved" });
  const screen = renderPage();
  jest.setSystemTime(new Date("2026-05-03T08:05:00Z"));
  const rating = screen.getByLabelText("Energy, 4 of 7, Moderate energy");
  fireEvent.press(rating);
  expect(rating.props.accessibilityState.checked).toBe(true);
  fireEvent.press(screen.getByLabelText("Optional details"));
  fireEvent.press(screen.getByLabelText("Emotions, Happy"));
  fireEvent.press(screen.getByLabelText("Emotions, Tired"));
  fireEvent.press(screen.getByLabelText("Activity, rest"));
  fireEvent.changeText(screen.getByLabelText("Notes"), "Synthetic entry");
  jest.setSystemTime(new Date("2026-05-03T08:05:12Z"));
  fireEvent.press(screen.getByText("Save check-in"));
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
  expect(screen.getByLabelText("Notes").props.value).toBe("Synthetic entry");
  jest.setSystemTime(new Date("2026-05-03T08:06:00Z"));
  fireEvent.press(screen.getByText("Retry save"));
  expect(post.mock.calls[1][1]).toEqual(post.mock.calls[0][1]);
  expect(randomUUID).toHaveBeenCalledTimes(1);
  fireEvent.press(await screen.findByText("View entry"));
  expect(screen.navigation.replace).toHaveBeenCalledWith("DiaryEntry", { id: "saved" });
});

it("preserves the submitted draft while directing an unenrolled owner to Settings", async () => {
  post.mockRejectedValueOnce(createApiError({ message: "Key required", status: 401 }));
  const screen = renderPage();
  const label = "Energy, 4 of 7, Moderate energy";
  fireEvent.press(screen.getByLabelText(label));
  fireEvent.press(screen.getByText("Save check-in"));
  fireEvent.press(await screen.findByText("Open Settings"));
  expect(screen.navigation.push).toHaveBeenCalledWith("Settings", { fromCapture: true });
  expect(screen.getByLabelText(label).props.accessibilityState.checked).toBe(true);
  expect(screen.getByText("Retry save")).toBeTruthy();
});

it("requires all four prompt ratings and blocks duplicate taps while saving", async () => {
  post.mockResolvedValueOnce({ id: "saved" });
  const screen = renderPage(promptId);
  fireEvent.press(screen.getByLabelText("Pleasantness, 1 of 7, Extremely unpleasant"));
  fireEvent.press(screen.getByLabelText("Emotional activation, 7 of 7, Very high activation"));
  fireEvent.press(screen.getByLabelText("Energy, 2 of 7, Very little energy"));
  fireEvent.press(screen.getByText("Save check-in"));
  expect(post).not.toHaveBeenCalled();
  fireEvent.press(screen.getByLabelText("Stress, 4 of 7, Moderate stress"));
  fireEvent.press(screen.getByText("Save check-in"));
  fireEvent.press(screen.getByText("Save check-in..."));
  expect(post).toHaveBeenCalledTimes(1);
  expect(post).toHaveBeenCalledWith(
    "/diary",
    expect.objectContaining({
      prompt_id: promptId,
      source: "prompt",
      pleasantness: 1,
      activation: 7,
      energy: 2,
      stress: 4
    }),
    expect.anything()
  );
  expect(await screen.findByText("Saved to your diary")).toBeTruthy();
});

it("skips without transmitting any draft ratings", async () => {
  post.mockResolvedValueOnce(undefined);
  const screen = renderPage(promptId);
  fireEvent.press(screen.getByLabelText("Stress, 4 of 7, Moderate stress"));
  fireEvent.press(screen.getByText("Skip prompt"));
  expect(await screen.findByText("Prompt skipped")).toBeTruthy();
  expect(post).toHaveBeenCalledTimes(1);
  expect(post).toHaveBeenCalledWith(
    `/diary/prompts/${promptId}/skip`,
    undefined,
    expect.anything()
  );
  expect(randomUUID).not.toHaveBeenCalled();
});
