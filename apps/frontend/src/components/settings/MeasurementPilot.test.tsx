import { act, fireEvent, render } from "@testing-library/react-native";

import { apiGet, apiPost } from "../../api/client";
import { createApiError } from "../../api/errors";
import type { Pilot } from "../../api/pilot";
import { ReminderContext } from "../../hooks/useReminders";
import type { ReminderStatus } from "../../reminders/model";
import { defaultPreferences } from "../../reminders/schedule";
import { currentQuestionnaire } from "../../utils/questionnaire";
import MeasurementPilot from "./MeasurementPilot";

jest.mock("@react-navigation/native", () => ({
  useFocusEffect: (effect: () => void) => require("react").useEffect(effect, [effect])
}));
jest.mock("../../api/client", () => ({ apiGet: jest.fn(), apiPost: jest.fn() }));

const get = jest.mocked(apiGet);
const post = jest.mocked(apiPost);
const preferences = { ...defaultPreferences("synthetic"), enabled: true };
const scheduled: Pilot = {
  id: "pilot-1",
  status: "scheduled",
  first_day: "2026-10-30",
  last_day: "2026-11-12",
  time_zone: "America/New_York",
  questionnaire_version: "v1",
  elapsed_days: 0
};

function card(status: ReminderStatus = "ready", deviceId = "phone", prefs = preferences) {
  const value = {
    preferences: prefs,
    status,
    deviceId,
    apply: jest.fn(),
    ownerChanged: jest.fn(),
    started: jest.fn(),
    finished: jest.fn()
  };
  return (
    <ReminderContext.Provider value={value}>
      <MeasurementPilot />
    </ReminderContext.Provider>
  );
}

beforeEach(() => {
  jest.resetAllMocks();
  get.mockResolvedValue(null);
});

async function openPilot(status: ReminderStatus = "ready") {
  const screen = await render(card(status));
  await fireEvent.press(screen.getByText("Research study"));
  return screen;
}

it("shows only the pilot status until opened and closes consent when collapsed", async () => {
  const screen = await render(card());
  expect(await screen.findByText("Not enrolled")).toBeTruthy();
  expect(screen.queryByText("Review pilot")).toBeNull();
  await fireEvent.press(screen.getByText("Research study"));
  await fireEvent.press(screen.getByText("Review pilot"));
  expect(screen.getByText("I agree, start tomorrow")).toBeTruthy();
  await fireEvent.press(screen.getByText("Research study"));
  await fireEvent.press(screen.getByText("Research study"));
  expect(screen.queryByText("I agree, start tomorrow")).toBeNull();
  expect(screen.getByText("Review pilot")).toBeTruthy();
  expect(post).not.toHaveBeenCalled();
});

it("requires separate consent before sending the saved schedule and no diary answers", async () => {
  post.mockResolvedValue(scheduled);
  const screen = await openPilot();
  await fireEvent.press(await screen.findByText("Review pilot"));
  expect(get).toHaveBeenCalledWith("/diary/pilot/current", { signal: expect.any(AbortSignal) });
  expect(screen.getByText(/10–15 seconds/)).toBeTruthy();
  expect(screen.getByText(/08:00–11:00, 12:00–15:00, 17:00–20:00/)).toBeTruthy();
  expect(screen.getByText(/private server/)).toBeTruthy();
  expect(screen.getByText(/stay in Diary/)).toBeTruthy();
  expect(screen.queryByText(/synthetic/)).toBeNull();
  await fireEvent.press(screen.getByText("Cancel"));
  expect(post).not.toHaveBeenCalled();
  await fireEvent.press(screen.getByText("Review pilot"));
  await fireEvent.press(screen.getByText("I agree, start tomorrow"));
  expect(post).toHaveBeenCalledTimes(1);
  expect(post).toHaveBeenCalledWith(
    "/diary/pilot/start",
    {
      consent: true,
      device_id: "phone",
      preferences,
      time_zone: Intl.DateTimeFormat().resolvedOptions().timeZone,
      questionnaire_version: currentQuestionnaire().version
    },
    { signal: expect.any(AbortSignal) }
  );
  expect(await screen.findByText("Scheduled")).toBeTruthy();
  expect(screen.getByText(/2026-10-30 through 2026-11-12 in America\/New_York/)).toBeTruthy();
  expect(screen.queryByText("Review pilot")).toBeNull();
});

it("requires an enrolled device and all three enabled windows with reminders ready", async () => {
  const screen = await openPilot("syncPending");
  expect(await screen.findByText(/Enable all three/)).toBeTruthy();
  expect(screen.queryByText("Review pilot")).toBeNull();
  await screen.rerender(card("ready", ""));
  expect(screen.queryByText("Review pilot")).toBeNull();
  const partial = defaultPreferences("synthetic");
  partial.enabled = true;
  partial.windows[1].enabled = false;
  await screen.rerender(card("ready", "phone", partial));
  expect(screen.queryByText("Review pilot")).toBeNull();
  await screen.rerender(card());
  expect(screen.getByText("Review pilot")).toBeTruthy();
  expect(post).not.toHaveBeenCalled();
});

it("accepts withdrawal with reminders disabled and leaves reminder settings alone", async () => {
  get.mockResolvedValue({ ...scheduled, status: "active", elapsed_days: 3 });
  post.mockResolvedValue({ ...scheduled, status: "stopped" });
  const screen = await openPilot("off");
  expect(await screen.findByText("Day 4 of 14")).toBeTruthy();
  expect(screen.queryByText(/reflection/)).toBeNull();
  expect(screen.getByText(/end date stays fixed/)).toBeTruthy();
  await fireEvent.press(screen.getByText("Stop pilot"));
  expect(screen.getByText(/block future pilot exports/)).toBeTruthy();
  expect(post).not.toHaveBeenCalled();
  await fireEvent.press(screen.getByText("Confirm withdrawal"));
  expect(post).toHaveBeenCalledWith("/diary/pilot/pilot-1/stop", undefined, {
    signal: expect.any(AbortSignal)
  });
  expect(await screen.findByText("Withdrawn")).toBeTruthy();
  expect(screen.queryByText("Stop pilot")).toBeNull();
  await screen.rerender(card());
  expect(screen.getByText("Review new pilot")).toBeTruthy();
});

it("shows private weekly reflection prompts and only offers a new pilot after completion", async () => {
  get
    .mockResolvedValueOnce({ ...scheduled, status: "active", elapsed_days: 6 })
    .mockResolvedValueOnce({ ...scheduled, status: "finished", elapsed_days: 14 });
  const screen = await openPilot();
  expect(await screen.findByText("Week 1 reflection")).toBeTruthy();
  expect(screen.getByText(/anxious but exhausted.*relaxed but energized/)).toBeTruthy();
  expect(screen.getByText(/private offline note/)).toBeTruthy();
  expect(screen.queryByText("Review new pilot")).toBeNull();
  await fireEvent.press(screen.getByText("Refresh pilot"));
  expect(await screen.findByText("Week 2 reflection")).toBeTruthy();
  expect(screen.queryByText("Stop pilot")).toBeNull();
  expect(screen.getByText("Review new pilot")).toBeTruthy();
  expect(post).not.toHaveBeenCalled();
});

it("requires a refresh after an uncertain start and protects private failure details", async () => {
  get.mockRejectedValueOnce(createApiError({ status: 401, message: "private" }));
  post.mockRejectedValueOnce(createApiError({ status: 409, message: "private" }));
  const screen = await openPilot();
  expect(await screen.findByText(/owner key/)).toBeTruthy();
  await fireEvent.press(screen.getByText("Refresh pilot"));
  await fireEvent.press(await screen.findByText("Review pilot"));
  await fireEvent.press(screen.getByText("I agree, start tomorrow"));
  expect(await screen.findByText(/all three windows have synced/)).toBeTruthy();
  expect(screen.queryByText(/private/)).toBeNull();
  get.mockResolvedValueOnce(scheduled);
  await fireEvent.press(screen.getByText("Refresh pilot"));
  expect(await screen.findByText("Scheduled")).toBeTruthy();
  expect(post).toHaveBeenCalledTimes(1);
});

it("aborts a pending change on unmount and prevents double submission", async () => {
  get.mockResolvedValue(scheduled);
  let finish!: () => void;
  post.mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        finish = () => resolve({ ...scheduled, status: "stopped" });
      })
  );
  const screen = await openPilot();
  await fireEvent.press(await screen.findByText("Stop pilot"));
  await fireEvent.press(screen.getByText("Confirm withdrawal"));
  const button = screen.getByRole("button", { name: "Confirm withdrawal..." });
  expect(button).toBeDisabled();
  await fireEvent.press(button);
  const signal = post.mock.calls[0][2]?.signal;
  expect(signal?.aborted).toBe(false);
  await screen.unmount();
  expect(signal?.aborted).toBe(true);
  await act(async () => finish());
  expect(post).toHaveBeenCalledTimes(1);
});
