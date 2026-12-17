import { act, fireEvent, render, waitFor } from "@testing-library/react-native";

import { verifyAndSaveOwnerKey } from "../api/client";
import { createApiError } from "../api/errors";
import { forgetOwnerKey, readOwnerKey } from "../api/ownerKey";
import { currentPilot } from "../api/pilot";
import { getWearableStatus } from "../api/wearables";
import { useReminders } from "../hooks/useReminders";
import SettingsPage from "../pages/SettingsPage";
import { readStart } from "../router/startPreference";
import SettingsScreen from "./SettingsScreen";

jest.mock("@react-navigation/native", () => ({
  useFocusEffect: (effect: () => void) => require("react").useEffect(effect, [effect])
}));

jest.mock("../api/wearables");
jest.mock("../api/pilot");
jest.mock("../router/startPreference");
jest.mock("../hooks/useReminders", () => ({ useReminders: jest.fn() }));
jest.mock("../api/client", () => ({ verifyAndSaveOwnerKey: jest.fn() }));
jest.mock("../api/ownerKey", () => ({ readOwnerKey: jest.fn(), forgetOwnerKey: jest.fn() }));

const mockedStatus = jest.mocked(getWearableStatus);

describe("SettingsScreen", () => {
  beforeEach(() => {
    jest.resetAllMocks();
    jest.mocked(useReminders).mockReturnValue({
      status: "off",
      preferences: null,
      apply: jest.fn(),
      started: jest.fn(),
      finished: jest.fn(),
      ownerChanged: jest.fn()
    });
    jest.mocked(readOwnerKey).mockResolvedValue("t".repeat(32));
    jest.mocked(readStart).mockResolvedValue("Dashboard");
    jest.mocked(currentPilot).mockResolvedValue(null);
    mockedStatus.mockResolvedValue({ status: "disconnected" });
  });

  it("enrolls before loading protected settings and forgets the local key", async () => {
    jest.mocked(readOwnerKey).mockResolvedValue(null);
    const { getByLabelText, getByText, queryByText } = await render(<SettingsScreen />);
    await waitFor(() => expect(getByLabelText("Owner key").props.editable).toBe(true));
    expect(mockedStatus).not.toHaveBeenCalled();
    expect(currentPilot).not.toHaveBeenCalled();
    expect(queryByText("Reminders")).toBeNull();
    expect(queryByText("Start screen")).toBeNull();
    expect(readStart).not.toHaveBeenCalled();
    const field = getByLabelText("Owner key");
    expect(field.props.secureTextEntry).toBe(true);
    await fireEvent.changeText(field, "a".repeat(35));
    await fireEvent.press(getByText("Verify and save"));
    await waitFor(() => expect(getByText("Disconnected")).toBeTruthy());
    expect(getByText("Reminders")).toBeTruthy();
    expect(getByText("Start screen")).toBeTruthy();
    expect(getByText("Research study")).toBeTruthy();
    expect(currentPilot).toHaveBeenCalledTimes(1);
    expect(verifyAndSaveOwnerKey).toHaveBeenCalledWith("a".repeat(35));
    await fireEvent.press(getByText("Diary access"));
    expect(getByLabelText("Owner key").props.value).toBe("");
    await fireEvent.press(getByText("Forget key"));
    await waitFor(() => expect(queryByText("Watch connection")).toBeNull());
    expect(queryByText("Research study")).toBeNull();
    expect(queryByText("Reminders")).toBeNull();
    expect(queryByText("Start screen")).toBeNull();
    expect(forgetOwnerKey).toHaveBeenCalledTimes(1);
    expect(mockedStatus).toHaveBeenCalledTimes(1);
  });

  it("summarizes saved settings and clears a replacement key on collapse", async () => {
    const screen = await render(<SettingsScreen />);
    expect(await screen.findByText("Disconnected")).toBeTruthy();
    expect(screen.getByText("Off")).toBeTruthy();
    expect(
      screen.getByRole("button", { name: "Start screen, Trends", expanded: false })
    ).toBeTruthy();
    expect(screen.getByText("Not enrolled")).toBeTruthy();
    expect(screen.queryByText(/Diary server/)).toBeNull();
    expect(screen.queryByLabelText("Owner key")).toBeNull();
    expect(screen.queryByText("Refresh status")).toBeNull();
    expect(screen.queryByText(/Enable all three/)).toBeNull();
    const access = screen.getByRole("button", { name: "Diary access, Key saved on this device" });
    expect(access).toHaveProp("accessibilityState", expect.objectContaining({ expanded: false }));
    await fireEvent.press(access);
    expect(access).toHaveProp("accessibilityState", expect.objectContaining({ expanded: true }));
    await fireEvent.changeText(screen.getByLabelText("Owner key"), "x".repeat(32));
    await fireEvent.press(access);
    expect(screen.queryByLabelText("Owner key")).toBeNull();
    await fireEvent.press(access);
    expect(screen.getByLabelText("Owner key")).toHaveDisplayValue("");
    expect(verifyAndSaveOwnerKey).not.toHaveBeenCalled();
    expect(mockedStatus).toHaveBeenCalledTimes(1);
  });

  it("opens diary access first when another page needs a replacement key", async () => {
    const route = { name: "Settings" as const, key: "settings", params: { access: true } };
    const screen = await render(<SettingsPage navigation={{} as never} route={route} />);

    expect(await screen.findByLabelText("Owner key")).toBeEnabled();
    expect(screen.getAllByRole("button")[0]).toHaveProp(
      "accessibilityLabel",
      expect.stringMatching(/Diary access/)
    );
    expect(screen.getByText("Watch connection")).toBeTruthy();
  });

  it("clears private navigation history only after forgetting the key succeeds", async () => {
    const navigation = { reset: jest.fn() };
    const route = { name: "Settings" as const, key: "settings", params: { fromCapture: true } };
    const screen = await render(<SettingsPage navigation={navigation as never} route={route} />);
    expect(await screen.findByText("Watch connection")).toBeTruthy();
    jest.mocked(forgetOwnerKey).mockRejectedValueOnce(new Error("Storage unavailable"));
    await fireEvent.press(screen.getByText("Forget key"));
    expect(await screen.findByText(/Could not update owner access/)).toBeTruthy();
    expect(navigation.reset).not.toHaveBeenCalled();

    await fireEvent.press(screen.getByText("Forget key"));
    expect(await screen.findByText("Key removed from this device.")).toBeTruthy();
    expect(navigation.reset).toHaveBeenCalledWith({
      index: 0,
      routes: [{ name: "Settings", key: "settings" }]
    });
    expect(screen.queryByText("Watch connection")).toBeNull();
    expect(screen.getByLabelText("Owner key")).toBeEnabled();

    await fireEvent.changeText(screen.getByLabelText("Owner key"), "r".repeat(35));
    await fireEvent.press(screen.getByText("Verify and save"));
    expect(await screen.findByText("Watch connection")).toBeTruthy();
    expect(navigation.reset).toHaveBeenCalledTimes(1);
  });

  it.each([
    ["disconnected", "Disconnected", /without connecting a wearable/],
    ["migration_required", "Reconnect later", /Google Health.*grant access again/],
    ["invalid_settings", "Setup needed", /Google Health.*diary server.*check in.*diary/],
    ["demo", "Demo", /sample data/],
    ["connected", "Connected", /save a check-in/]
  ] as const)(
    "explains %s without presenting retired setup controls",
    async (status, title, message) => {
      mockedStatus.mockResolvedValue({ status });
      const { findByText, getByText, queryByText } = await render(<SettingsScreen />);

      expect(await findByText(title)).toBeTruthy();
      expect(queryByText(message)).toBeNull();
      await fireEvent.press(getByText("Watch connection"));
      expect(getByText(message)).toBeTruthy();
      expect(
        queryByText(
          /Connect Fitbit|Connect Google Health|Reconnect Google Health|Disconnect Google Health|OAuth Configuration|Fitbit Client Secret|startup logs/
        )
      ).toBeNull();
      expect(mockedStatus).toHaveBeenCalledTimes(1);
    }
  );

  it("opens only the watch details when coming from Health", async () => {
    const screen = await render(<SettingsScreen startWithWatch />);
    expect(await screen.findByText(/without connecting a wearable/)).toBeTruthy();
    expect(screen.getByText("Refresh status")).toBeTruthy();
    expect(screen.queryByLabelText("Owner key")).toBeNull();
    expect(screen.queryByText(/Enable all three/)).toBeNull();
  });

  it("distinguishes an unavailable status from a disconnected wearable and allows retry", async () => {
    mockedStatus.mockRejectedValueOnce(new Error("Status request failed."));
    const { findByText, getByText, queryByText } = await render(<SettingsScreen />);
    expect(await findByText(/Could not check wearable sync/)).toBeTruthy();
    expect(queryByText("Disconnected")).toBeNull();
    await fireEvent.press(getByText("Watch connection"));
    await fireEvent.press(getByText("Try again"));
    expect(await findByText("Disconnected")).toBeTruthy();
    expect(mockedStatus).toHaveBeenCalledTimes(2);
  });

  it("clears a stale connected status if access is revoked", async () => {
    mockedStatus
      .mockResolvedValueOnce({ status: "connected" })
      .mockRejectedValueOnce(createApiError({ status: 401, message: "Owner key rejected." }));
    const { findByText, getByText, queryByText } = await render(<SettingsScreen />);
    expect(await findByText("Connected")).toBeTruthy();
    await fireEvent.press(getByText("Watch connection"));
    await fireEvent.press(getByText("Refresh status"));
    expect(await findByText(/Verify your owner key in Diary access/)).toBeTruthy();
    expect(queryByText("Connected")).toBeNull();
  });

  it("cancels an outstanding check on owner key replacement and ignores the old response", async () => {
    let finish!: () => void;
    mockedStatus.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          finish = () => resolve({ status: "connected" });
        })
    );
    const { findByText, getByLabelText, getByText, queryByText } = await render(<SettingsScreen />);
    expect(await findByText("Checking wearable connection...")).toBeTruthy();
    const [signal] = mockedStatus.mock.calls[0];
    expect(signal.aborted).toBe(false);
    await fireEvent.press(getByText("Diary access"));
    await fireEvent.changeText(getByLabelText("Owner key"), "b".repeat(35));
    await fireEvent.press(getByText("Verify and save"));
    expect(await findByText("Disconnected")).toBeTruthy();
    expect(signal.aborted).toBe(true);
    await act(async () => finish());
    expect(queryByText("Connected")).toBeNull();
  });
});
