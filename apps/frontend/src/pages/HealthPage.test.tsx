import { fireEvent, render } from "@testing-library/react-native";

import { apiGet } from "../api/client";
import { createApiError } from "../api/errors";
import HealthPage from "./HealthPage";

jest.mock("@react-navigation/native", () => ({
  useFocusEffect: (effect: () => void) => require("react").useEffect(effect, [effect])
}));
jest.mock("../api/client", () => ({ apiGet: jest.fn() }));

const get = jest.mocked(apiGet);
const navigate = jest.fn();

function openHealth() {
  return render(
    <HealthPage navigation={{ navigate } as never} route={{ name: "Health", key: "health" }} />
  );
}

beforeEach(() => {
  jest.resetAllMocks();
});

it.each([
  ["disconnected", "Disconnected", /without connecting a wearable/],
  ["migration_required", "Reconnect later", /Google Health.*grant access again/],
  ["invalid_settings", "Setup needed", /still check in and read your diary/],
  ["demo", "Demo", /sample data/],
  ["connected", "Connected", /save a check-in/]
] as const)("explains the %s status and opens watch settings", async (status, title, message) => {
  get.mockResolvedValue({ status });
  const screen = await openHealth();

  expect(await screen.findByText(title)).toBeTruthy();
  expect(screen.getByText(message)).toBeTruthy();
  expect(screen.queryByText(/startup logs|OAuth/)).toBeNull();
  await fireEvent.press(screen.getByRole("button", { name: "Watch settings" }));
  expect(navigate).toHaveBeenCalledWith("Settings", { watch: true });
});

it("offers read-only history without fetching old readings or requests on Health", async () => {
  get.mockResolvedValue({ status: "disconnected" });
  const screen = await openHealth();

  expect(await screen.findByText("Disconnected")).toBeTruthy();
  expect(screen.getByRole("header", { name: "Fitbit history" })).toBeTruthy();
  expect(screen.getByText(/read-only.*separate from your ratings/)).toBeTruthy();
  await fireEvent.press(screen.getByRole("button", { name: "Past readings" }));
  expect(navigate).toHaveBeenCalledWith("Features");
  await fireEvent.press(screen.getByRole("button", { name: "Past requests" }));
  expect(navigate).toHaveBeenCalledWith("Requests");
  expect(get).toHaveBeenCalledTimes(1);
  expect(get).toHaveBeenCalledWith("/wearables/status", { signal: expect.any(AbortSignal) });
});

it("keeps history reachable when the connection check fails and retries on request", async () => {
  get
    .mockRejectedValueOnce(new Error("private details"))
    .mockResolvedValueOnce({ status: "connected" });
  const screen = await openHealth();

  expect(await screen.findByText("Unavailable")).toBeTruthy();
  expect(screen.queryByText(/Disconnected|private details/)).toBeNull();
  expect(screen.getByText(/still check in/)).toBeTruthy();
  expect(screen.getByRole("button", { name: "Past readings" })).toBeEnabled();
  expect(get).toHaveBeenCalledTimes(1);
  await fireEvent.press(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByText("Connected")).toBeTruthy();
  expect(screen.queryByText("Try again")).toBeNull();
  expect(get).toHaveBeenCalledTimes(2);
});

it("directs a rejected key to diary access without retrying", async () => {
  get.mockRejectedValue(createApiError({ status: 401, message: "Owner key rejected." }));
  const screen = await openHealth();

  expect(await screen.findByText(/Verify your key/)).toBeTruthy();
  expect(screen.queryByText("Try again")).toBeNull();
  await fireEvent.press(screen.getByRole("button", { name: "Open diary access" }));
  expect(navigate).toHaveBeenCalledWith("Settings", { access: true });
  expect(get).toHaveBeenCalledTimes(1);
});

it("shows the allowed and missing readings without starting consent from Health", async () => {
  get.mockResolvedValue({ google_health: true, status: "partial", granted: ["heart_rate"] });
  const screen = await openHealth();
  expect(await screen.findByText("Some permissions granted · Sync off")).toBeTruthy();
  expect(
    screen.getByText(
      /allowed access to heart rate.*haven’t allowed access to steps and sleep.*Automatic sync is off/
    )
  ).toBeTruthy();
  expect(screen.queryByText("Review permissions")).toBeNull();
  await fireEvent.press(screen.getByRole("button", { name: "Watch settings" }));
  expect(navigate).toHaveBeenCalledWith("Settings", { watch: true });
});

it("distinguishes empty, unsupported and unapproved readings on Health", async () => {
  get.mockResolvedValue({
    google_health: true,
    status: "partial",
    granted: ["steps", "sleep"],
    sync: {
      steps: { status: "absent", last_success_at: "2026-12-16T17:10:00Z" },
      heart_rate: { status: "denied" },
      sleep: { status: "unsupported" }
    }
  });
  const screen = await openHealth();
  expect(await screen.findByText("0 of 2 up to date")).toBeTruthy();
  expect(screen.queryByText(/Automatic sync is off|No permission/)).toBeNull();
  await fireEvent.press(screen.getByText("Sync details"));
  expect(screen.getByLabelText(/Steps, No new readings.*Last successful sync/)).toBeTruthy();
  expect(screen.getByLabelText("Heart rate, No permission")).toBeTruthy();
  expect(screen.getByLabelText("Sleep, Not supported. No successful sync yet")).toBeTruthy();
  expect(get).toHaveBeenCalledTimes(1);
});
