import { act, fireEvent, render, waitFor } from "@testing-library/react-native";

import { verifyAndSaveOwnerKey } from "../api/client";
import { createApiError } from "../api/errors";
import { forgetOwnerKey, readOwnerKey } from "../api/ownerKey";
import { currentPilot } from "../api/pilot";
import { getWearableStatus } from "../api/wearables";
import { useReminders } from "../hooks/useReminders";
import SettingsPage from "../pages/SettingsPage";
import SettingsScreen from "./SettingsScreen";

jest.mock("@react-navigation/native", () => ({
  useFocusEffect: (effect: () => void) => require("react").useEffect(effect, [effect])
}));

jest.mock("../api/wearables");
jest.mock("../api/pilot");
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
    jest.mocked(currentPilot).mockResolvedValue(null);
    mockedStatus.mockResolvedValue("disconnected");
  });

  it("enrolls before loading protected settings and forgets the local key", async () => {
    jest.mocked(readOwnerKey).mockResolvedValue(null);
    const { getByLabelText, getByText, queryByText } = await render(<SettingsScreen />);
    await waitFor(() => expect(getByLabelText("Owner key").props.editable).toBe(true));
    expect(mockedStatus).not.toHaveBeenCalled();
    expect(currentPilot).not.toHaveBeenCalled();
    expect(queryByText("Check-in reminders")).toBeNull();
    const field = getByLabelText("Owner key");
    expect(field.props.secureTextEntry).toBe(true);
    await fireEvent.changeText(field, "a".repeat(35));
    await fireEvent.press(getByText("Verify and save"));
    await waitFor(() => expect(getByText("Disconnected")).toBeTruthy());
    expect(getByText("Check-in reminders")).toBeTruthy();
    expect(getByText("Questionnaire pilot")).toBeTruthy();
    expect(currentPilot).toHaveBeenCalledTimes(1);
    expect(verifyAndSaveOwnerKey).toHaveBeenCalledWith("a".repeat(35));
    expect(getByLabelText("Owner key").props.value).toBe("");
    await fireEvent.press(getByText("Forget key"));
    await waitFor(() => expect(queryByText("Wearable sync")).toBeNull());
    expect(queryByText("Questionnaire pilot")).toBeNull();
    expect(queryByText("Check-in reminders")).toBeNull();
    expect(forgetOwnerKey).toHaveBeenCalledTimes(1);
    expect(mockedStatus).toHaveBeenCalledTimes(1);
  });

  it("clears private navigation history only after forgetting the key succeeds", async () => {
    const navigation = { reset: jest.fn() };
    const route = { name: "Settings" as const, key: "settings", params: { fromCapture: true } };
    const screen = await render(<SettingsPage navigation={navigation as never} route={route} />);
    expect(await screen.findByText("Wearable sync")).toBeTruthy();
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
    expect(screen.queryByText("Wearable sync")).toBeNull();
    expect(screen.getByLabelText("Owner key")).toBeEnabled();

    await fireEvent.changeText(screen.getByLabelText("Owner key"), "r".repeat(35));
    await fireEvent.press(screen.getByText("Verify and save"));
    expect(await screen.findByText("Wearable sync")).toBeTruthy();
    expect(navigation.reset).toHaveBeenCalledTimes(1);
  });

  it.each([
    ["disconnected", "Disconnected", /without connecting a wearable/],
    ["migration_required", "Migration required", /Google Health.*grant access again/],
    ["invalid_settings", "Invalid settings", /server startup logs.*Google Health.*check in.*diary/],
    ["demo", "Demo", /sample data/],
    ["connected", "Connected", /save a check-in/]
  ] as const)(
    "explains %s without presenting retired setup controls",
    async (status, title, message) => {
      mockedStatus.mockResolvedValue(status);
      const { findByText, getByText, queryByText } = await render(<SettingsScreen />);

      expect(await findByText(title)).toBeTruthy();
      expect(getByText(message)).toBeTruthy();
      expect(queryByText(/Connect Fitbit|OAuth Configuration|Fitbit Client Secret/)).toBeNull();
      expect(mockedStatus).toHaveBeenCalledTimes(1);
    }
  );

  it("distinguishes an unavailable status from a disconnected wearable and allows retry", async () => {
    mockedStatus.mockRejectedValueOnce(new Error("Status request failed."));
    const { findByText, getByText, queryByText } = await render(<SettingsScreen />);
    expect(await findByText(/Could not check wearable sync/)).toBeTruthy();
    expect(queryByText("Disconnected")).toBeNull();
    await fireEvent.press(getByText("Try again"));
    expect(await findByText("Disconnected")).toBeTruthy();
    expect(mockedStatus).toHaveBeenCalledTimes(2);
  });

  it("clears a stale connected status if access is revoked", async () => {
    mockedStatus
      .mockResolvedValueOnce("connected")
      .mockRejectedValueOnce(createApiError({ status: 401, message: "Owner key rejected." }));
    const { findByText, getByText, queryByText } = await render(<SettingsScreen />);
    expect(await findByText("Connected")).toBeTruthy();
    await fireEvent.press(getByText("Refresh status"));
    expect(await findByText(/Verify your owner key above/)).toBeTruthy();
    expect(queryByText("Connected")).toBeNull();
  });

  it("cancels an outstanding check on owner key replacement and ignores the old response", async () => {
    let finish!: () => void;
    mockedStatus.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          finish = () => resolve("connected");
        })
    );
    const { findByText, getByLabelText, getByText, queryByText } = await render(<SettingsScreen />);
    expect(await findByText("Checking wearable connection...")).toBeTruthy();
    const [signal] = mockedStatus.mock.calls[0];
    expect(signal.aborted).toBe(false);
    await fireEvent.changeText(getByLabelText("Owner key"), "b".repeat(35));
    await fireEvent.press(getByText("Verify and save"));
    expect(await findByText("Disconnected")).toBeTruthy();
    expect(signal.aborted).toBe(true);
    await act(async () => finish());
    expect(queryByText("Connected")).toBeNull();
  });
});
