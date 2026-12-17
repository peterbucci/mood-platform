import { fireEvent, render } from "@testing-library/react-native";
import { Linking } from "react-native";

import { apiGet, apiPost } from "../api/client";
import type { WearableStatus } from "../api/wearables";
import AppRouter from "./AppRouter";

jest.mock(
  "react-native-safe-area-context",
  () => require("react-native-safe-area-context/jest/mock").default
);
jest.mock("expo-crypto", () => ({ randomUUID: () => "112af780-37fa-4124-b1ad-64a273d21a84" }));
jest.mock("../api/ownerKey", () => ({ readOwnerKey: async () => "a".repeat(32) }));
jest.mock("../api/client", () => ({ apiGet: jest.fn(), apiPost: jest.fn() }));
jest.mock("../api/pilot", () => ({ currentPilot: async () => null }));
jest.mock("./startPreference", () => ({ readStart: async () => "Settings" }));
jest.mock("../reminders/launch", () => ({ readLaunchReminder: async () => ({}) }));
jest.mock("../reminders/notifications", () => ({ lastReminderId: () => null }));
jest.mock(
  "../reminders/ReminderProvider",
  () =>
    ({ children }: { children: unknown }) =>
      children
);

const connected: WearableStatus = {
  google_health: true,
  status: "connected",
  granted: ["steps", "heart_rate", "sleep"]
};
const cases: [string, WearableStatus | "unavailable" | "loading"][] = [
  ["the lookup is slow", "loading"],
  ["the lookup fails", "unavailable"],
  ["using the demo", { status: "demo" }],
  ["setup is invalid", { status: "invalid_settings", setup_issues: ["redirect_uri"] }],
  ["Fitbit needs migration", { status: "migration_required" }],
  ["disconnected", { status: "disconnected", google_health: true, granted: [] }],
  ["consent was declined", { status: "denied", google_health: true, granted: [] }],
  ["access expired", { status: "reconnect_required", google_health: true, granted: [] }],
  ["partially authorized", { status: "partial", google_health: true, granted: ["steps"] }],
  ["connected with sync off", connected],
  [
    "readings are pending, stale or failing",
    {
      ...connected,
      sync: {
        steps: { status: "pending" },
        heart_rate: {
          status: "stale",
          stale_reason: "reading",
          last_success_at: "2026-12-16T17:20:00Z",
          latest_reading_at: "2026-12-16T15:02:00Z"
        },
        sleep: { status: "error" }
      }
    }
  ],
  [
    "only some readings are available",
    {
      ...connected,
      sync: {
        steps: {
          status: "ok",
          last_success_at: "2026-12-16T17:20:00Z",
          latest_reading_at: "2026-12-16T17:18:00Z"
        },
        heart_rate: { status: "absent", last_success_at: "2026-12-16T17:20:00Z" },
        sleep: { status: "unsupported" }
      }
    }
  ]
];

afterEach(() => {
  jest.restoreAllMocks();
});

it.each(cases)("saves a check-in from Settings while %s", async (_, response) => {
  jest.spyOn(Linking, "getInitialURL").mockResolvedValue(null);
  const get = jest.mocked(apiGet).mockReset();
  if (response === "loading") get.mockReturnValue(new Promise(() => {}));
  else if (response === "unavailable") get.mockRejectedValue(new Error("Offline"));
  else get.mockResolvedValue(response);
  jest.mocked(apiPost).mockReset().mockResolvedValue({ id: "received" });

  const screen = await render(<AppRouter />);
  const watch = await screen.findByRole("button", { name: /^Watch connection/ });
  expect(get).toHaveBeenCalledWith("/wearables/status", { signal: expect.any(AbortSignal) });
  if (response !== "loading") {
    expect(watch).toBeEnabled();
    await fireEvent.press(watch);
  }
  await fireEvent.press(screen.getByRole("button", { name: "Check in" }));
  if (response === "loading") expect(get.mock.calls[0][1]!.signal!.aborted).toBe(true);
  await fireEvent.press(screen.getByLabelText("Energy, 4 of 7, Moderate energy"));
  await fireEvent.press(screen.getByText("Save check-in"));
  expect(await screen.findByText("Saved to your diary")).toBeTruthy();
  expect(apiPost).toHaveBeenCalledTimes(1);
  expect(apiPost).toHaveBeenCalledWith(
    "/diary",
    expect.objectContaining({ energy: 4 }),
    expect.anything()
  );
});
