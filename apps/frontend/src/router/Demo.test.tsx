import { act, fireEvent, render } from "@testing-library/react-native";
import { AppState } from "react-native";

import { apiGet, apiPost, verifyAndSaveOwnerKey } from "../api/client";
import { readOwnerKey, saveVerifiedKey } from "../api/ownerKey";
import examples from "../utils/fixtures/wearableSignals.json";
import AppRouter from "./AppRouter";

jest.mock(
  "react-native-safe-area-context",
  () => require("react-native-safe-area-context/jest/mock").default
);
jest.mock("../config/env", () => ({
  API_BASE_URL: "http://127.0.0.1:8095/api",
  DIARY_DEMO: true
}));
jest.mock("../api/ownerKey", () => ({ readOwnerKey: jest.fn(), saveVerifiedKey: jest.fn() }));
jest.mock("../reminders/notifications", () => ({ lastReminderId: () => null }));
jest.mock(
  "../reminders/ReminderProvider",
  () =>
    ({ children }: { children: unknown }) =>
      children
);

const originalFetch = global.fetch;
const initialState = AppState.currentState;
const request = jest.fn();
const response = (value: unknown) => ({
  ok: true,
  status: 200,
  text: async () => JSON.stringify(value)
});

beforeEach(() => {
  jest.clearAllMocks();
  request.mockReset();
  global.fetch = request;
  AppState.currentState = "active";
});

afterEach(() => {
  global.fetch = originalFetch;
  AppState.currentState = initialState;
  jest.useRealTimers();
});

it("never loads, saves or forwards an owner credential or starts a provider connection", async () => {
  request.mockResolvedValue(response([]));
  await apiGet("/diary", { headers: { Authorization: "Bearer fake" } });
  const [url, options] = request.mock.calls[0];
  expect(url).toBe("http://127.0.0.1:8095/api/diary");
  expect(options.headers.has("Authorization")).toBe(false);
  expect(options.credentials).toBe("omit");
  expect(options.redirect).toBe("error");
  await expect(verifyAndSaveOwnerKey("z".repeat(32))).rejects.toThrow("disabled");
  await expect(apiPost("/google-health/oauth/start")).rejects.toThrow("unavailable");
  await expect(apiPost("/diary/../google-health/oauth/start")).rejects.toThrow("unavailable");
  expect(request).toHaveBeenCalledTimes(1);
  expect(readOwnerKey).not.toHaveBeenCalled();
  expect(saveVerifiedKey).not.toHaveBeenCalled();
});

it("keeps the demo visible across screens and refreshes the pending sample", async () => {
  jest.useFakeTimers();
  const sample = { ...examples.current, entry_id: "1" };
  request
    .mockResolvedValueOnce(response([]))
    .mockResolvedValueOnce(response({ rows: [{ status: "skipped", skipped_at: sample.cutoff }] }))
    .mockResolvedValueOnce(response({ ...sample, status: "pending", signals: null }))
    .mockResolvedValueOnce(response({ ...sample, status: "available" }));

  const screen = await render(<AppRouter />);
  expect(await screen.findByText(/Use Check in to start/)).toBeTruthy();
  expect(screen.getByText("Demo")).toBeTruthy();
  await fireEvent.press(screen.getByRole("tab", { name: "Settings" }));
  expect(await screen.findByText(/^Skipped ·/)).toBeTruthy();
  expect(screen.queryByText("Watch connection")).toBeNull();
  expect(screen.queryByText("Diary access")).toBeNull();
  await fireEvent.press(screen.getByRole("tab", { name: "Health" }));
  expect(screen.getByText("Simulated watch readings")).toBeTruthy();
  await fireEvent.press(screen.getByText("Latest check-in"));
  expect(await screen.findByText(/still pending/)).toBeTruthy();
  expect(screen.getByText(/Sample readings will appear/)).toBeTruthy();
  await act(async () => jest.advanceTimersByTime(2_000));
  expect(await screen.findByText("72.5 bpm")).toBeTruthy();
  expect(screen.queryByText(/Sample readings will appear/)).toBeNull();
  await act(async () => jest.advanceTimersByTime(4_000));
  expect(request).toHaveBeenCalledTimes(4);
  expect(readOwnerKey).not.toHaveBeenCalled();
  await fireEvent.press(screen.getByRole("button", { name: "Check in" }));
  expect(screen.getByText("Use fictional entries only")).toBeTruthy();
  expect(screen.getByText("Save check-in")).toBeTruthy();
}, 30000);
