import { act, fireEvent, render } from "@testing-library/react-native";
import { AppState, Dimensions, Linking, Platform } from "react-native";

import { apiGet, apiPost } from "../../api/client";
import { createApiError } from "../../api/errors";
import { formatTimestamp } from "../../utils/featureFormatting";
import WearableSettings from "./WearableSettings";

jest.mock("@react-navigation/native", () => ({
  useFocusEffect: (effect: () => void) => require("react").useEffect(effect, [effect])
}));
jest.mock("../../api/client", () => ({ apiGet: jest.fn(), apiPost: jest.fn() }));

const get = jest.mocked(apiGet);
const post = jest.mocked(apiPost);
const url = "https://accounts.google.com/o/oauth2/v2/auth?state=example";
const disconnected = { status: "disconnected", google_health: true, granted: [] };
const connected = {
  status: "connected",
  google_health: true,
  granted: ["steps", "heart_rate", "sleep"]
};
const size = Dimensions.get("window");

beforeEach(() => {
  Dimensions.set({ window: { ...size, width: 320, fontScale: 1.5 } });
  get.mockReset().mockResolvedValue(disconnected);
  post.mockReset().mockResolvedValue({ authorization_url: url });
  jest.spyOn(Linking, "openURL").mockReset().mockResolvedValue(undefined);
});

afterEach(() => {
  Dimensions.set({ window: size });
  jest.restoreAllMocks();
});

it("explains automatic imports before consent without exposing previous sync details", async () => {
  const denied = { status: "denied" };
  get.mockResolvedValue({
    ...disconnected,
    sync: { steps: denied, heart_rate: denied, sleep: denied }
  });
  const screen = await render(<WearableSettings initiallyOpen />);
  expect(await screen.findByText(/read-only.*will sync automatically/)).toBeTruthy();
  expect(screen.queryByText(/Sync details|Automatic sync is off/)).toBeNull();
  expect(post).not.toHaveBeenCalled();
});

it("shows per-reading times separately from sync times and refreshes only local status", async () => {
  const pending = { status: "pending" };
  const last_success_at = "2026-12-16T17:20:00Z";
  const latest_reading_at = "2026-12-16T17:17:00Z";
  get
    .mockResolvedValueOnce({
      ...connected,
      sync: { steps: pending, heart_rate: pending, sleep: pending }
    })
    .mockResolvedValue({
      ...connected,
      sync: {
        steps: { status: "ok", last_success_at, latest_reading_at },
        heart_rate: { status: "error", last_success_at: "2026-12-16T17:10:00Z" },
        sleep: { status: "stale", last_success_at, latest_reading_at: "2026-12-12T07:00:00Z" }
      }
    });
  const screen = await render(<WearableSettings initiallyOpen />);
  expect(await screen.findByText("Waiting for first sync")).toBeTruthy();
  expect(screen.queryByText(/Automatic sync is off/)).toBeNull();
  await fireEvent.press(screen.getByText("Refresh status"));
  expect(await screen.findByText("1 of 3 up to date")).toBeTruthy();
  expect(screen.queryByText(/Latest reading/)).toBeNull();
  await fireEvent.press(screen.getByText("Sync details"));
  expect(
    screen.getByLabelText(
      `Steps, Up to date. Last successful sync ${formatTimestamp(last_success_at)}\nLatest reading ${formatTimestamp(latest_reading_at)}`
    )
  ).toBeTruthy();
  expect(screen.getByLabelText(/Heart rate, Sync failed.*Last successful sync/)).toBeTruthy();
  expect(screen.getByLabelText(/Sleep, Out of date/)).toBeTruthy();
  expect(get).toHaveBeenCalledTimes(2);
  expect(get).toHaveBeenLastCalledWith("/wearables/status", { signal: expect.any(AbortSignal) });
  expect(post).not.toHaveBeenCalled();
});

it("explains read access before opening the system browser, then rechecks on return", async () => {
  const events = jest.spyOn(AppState, "addEventListener").mockReturnValue({ remove: jest.fn() });
  const screen = await render(<WearableSettings />);
  expect(await screen.findByText("Disconnected")).toBeTruthy();
  expect(screen.queryByText("Connect Google Health")).toBeNull();
  await fireEvent.press(screen.getByText("Watch connection"));
  expect(
    screen.getByText(
      /check-ins.*read-only.*activity and fitness.*steps.*health metrics.*heart rate.*sleep.*Choose.*disconnect.*Automatic sync is off/
    )
  ).toBeTruthy();
  expect(post).not.toHaveBeenCalled();
  await fireEvent.press(screen.getByRole("button", { name: "Connect Google Health" }));
  expect(await screen.findByText(/Finish in your browser/)).toBeTruthy();
  expect(post).toHaveBeenCalledWith("/google-health/oauth/start", undefined, {
    signal: expect.any(AbortSignal)
  });
  expect(Linking.openURL).toHaveBeenCalledWith(url);
  expect(screen.queryByText(/state=example/)).toBeNull();
  expect(get).toHaveBeenCalledTimes(1);
  get.mockResolvedValue({ ...disconnected, status: "partial", granted: ["steps", "sleep"] });
  const onChange = events.mock.calls.find(([type]) => type === "change")![1] as (
    state: string
  ) => void;
  await act(async () => onChange("active"));
  expect(
    await screen.findByText(
      /allowed access to steps and sleep.*haven’t allowed access to heart rate/
    )
  ).toBeTruthy();
  expect(screen.getByRole("button", { name: "Review permissions" })).toBeEnabled();
  expect(screen.getByRole("button", { name: "Disconnect Google Health" })).toBeEnabled();
  expect(get).toHaveBeenCalledTimes(2);
  expect(post).toHaveBeenCalledTimes(1);
});

it.each([
  ["migration_required", "Reconnect Google Health", /Fitbit access has ended/],
  ["reconnect_required", "Reconnect Google Health", /access has ended.*diary still works/],
  ["denied", "Try again", /No readings were approved/]
] as const)(
  "allows another attempt after %s and a manual refresh",
  async (status, action, explanation) => {
    get.mockResolvedValueOnce({ ...disconnected, status }).mockResolvedValue(connected);
    const screen = await render(<WearableSettings initiallyOpen />);
    expect(await screen.findByText(explanation)).toBeTruthy();
    await fireEvent.press(screen.getByText(action));
    expect(Linking.openURL).toHaveBeenCalledWith(url);
    await fireEvent.press(screen.getByText("Refresh status"));
    expect(await screen.findByText("Connected to Google Health")).toBeTruthy();
    expect(
      screen.getByText(/read steps, heart rate and sleep.*Automatic sync is off/)
    ).toBeTruthy();
    expect(screen.queryByText(action)).toBeNull();
  }
);

it.each([
  ["confirmed", /Disconnected.*past readings are still here/],
  ["unconfirmed", /Disconnected here.*Google Account.*third-party connections.*remove this app/],
  ["not_needed", /Disconnected.*past readings are still here/]
] as const)(
  "requires confirmation and explains the %s revocation result",
  async (revocation, message) => {
    get.mockResolvedValueOnce(connected);
    post.mockResolvedValue({ revocation });
    const screen = await render(<WearableSettings initiallyOpen />);
    await fireEvent.press(await screen.findByText("Disconnect Google Health"));
    expect(screen.getByText(/diary and past readings will stay/)).toBeTruthy();
    await fireEvent.press(screen.getByText("Keep connection"));
    await fireEvent.press(screen.getByText("Disconnect Google Health"));
    expect(post).not.toHaveBeenCalled();
    await fireEvent.press(screen.getByText("Disconnect"));
    expect(post).toHaveBeenCalledWith("/google-health/oauth/unlink", undefined, {
      signal: expect.any(AbortSignal)
    });
    expect(await screen.findByText("Disconnected")).toBeTruthy();
    expect(screen.getByText(message)).toBeTruthy();
    expect(screen.getByRole("button", { name: "Connect Google Health" })).toBeEnabled();
    expect(screen.queryByText("Disconnect Google Health")).toBeNull();
    expect(Linking.openURL).not.toHaveBeenCalled();
  }
);

it("does not claim a disconnect on a failed request or reveal error details", async () => {
  get.mockResolvedValue(connected);
  post.mockRejectedValue(new Error("private response"));
  const screen = await render(<WearableSettings initiallyOpen />);
  await fireEvent.press(await screen.findByText("Disconnect Google Health"));
  await fireEvent.press(screen.getByText("Disconnect"));
  expect(await screen.findByText(/couldn’t confirm disconnection/)).toBeTruthy();
  expect(screen.queryByText(/private response|Disconnected/)).toBeNull();
  expect(screen.getByRole("button", { name: "Refresh status" })).toBeEnabled();
});

it("keeps unsafe links out of the browser and recovers from a rejected key", async () => {
  post.mockResolvedValueOnce({ authorization_url: "https://example.org/private" });
  const screen = await render(<WearableSettings initiallyOpen />);
  await fireEvent.press(await screen.findByText("Connect Google Health"));
  expect(await screen.findByText(/Couldn’t open Google/)).toBeTruthy();
  expect(screen.queryByText(/private/)).toBeNull();
  const rejected = createApiError({ status: 401, message: "private" });
  post.mockRejectedValueOnce(rejected);
  get.mockRejectedValueOnce(rejected);
  await fireEvent.press(screen.getByText("Connect Google Health"));
  expect(await screen.findByText(/Verify your owner key/)).toBeTruthy();
  expect(screen.queryByText(/Connect Google Health|private/)).toBeNull();
  expect(Linking.openURL).not.toHaveBeenCalled();
});

it("cancels a pending start and ignores the response after unmount", async () => {
  let finish!: () => void;
  post.mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        finish = () => resolve({ authorization_url: url });
      })
  );
  const screen = await render(<WearableSettings initiallyOpen />);
  await fireEvent.press(await screen.findByText("Connect Google Health"));
  expect(screen.getByRole("button", { name: "Refresh status" })).toBeDisabled();
  const signal = post.mock.calls[0][2]!.signal!;
  await screen.unmount();
  expect(signal.aborted).toBe(true);
  await act(async () => finish());
  expect(Linking.openURL).not.toHaveBeenCalled();
});

it("leaves the owner tab open on web and refreshes when it regains focus", async () => {
  jest.replaceProperty(Platform, "OS", "web");
  const tab = { opener: {}, location: { replace: jest.fn() }, close: jest.fn() };
  const open = jest.fn().mockReturnValueOnce(null).mockReturnValue(tab);
  const addEventListener = jest.fn();
  const removeEventListener = jest.fn();
  const original = {
    open: window.open,
    addEventListener: window.addEventListener,
    removeEventListener: window.removeEventListener
  };
  Object.assign(window, { open, addEventListener, removeEventListener });
  try {
    const screen = await render(<WearableSettings initiallyOpen />);
    await fireEvent.press(await screen.findByText("Connect Google Health"));
    expect(await screen.findByText(/Allow this site to open a new tab/)).toBeTruthy();
    expect(post).not.toHaveBeenCalled();
    await fireEvent.press(screen.getByText("Connect Google Health"));
    expect(open).toHaveBeenCalledWith("about:blank", "_blank");
    expect(tab.opener).toBeNull();
    expect(tab.location.replace).toHaveBeenCalledWith(url);
    expect(Linking.openURL).not.toHaveBeenCalled();
    const onFocus = addEventListener.mock.calls.find(([type]) => type === "focus")![1];
    get.mockResolvedValue(connected);
    await act(async () => onFocus());
    expect(await screen.findByText("Connected to Google Health")).toBeTruthy();
    expect(removeEventListener).toHaveBeenCalledWith("focus", onFocus);
  } finally {
    Object.assign(window, original);
  }
});
