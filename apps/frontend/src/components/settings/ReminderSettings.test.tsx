import { fireEvent, render } from "@testing-library/react-native";
import { Linking } from "react-native";

import { useReminders } from "../../hooks/useReminders";
import { ReminderSetupError } from "../../reminders/model";
import { defaultPreferences } from "../../reminders/schedule";
import ReminderSettings from "./ReminderSettings";

jest.mock("../../hooks/useReminders", () => ({ useReminders: jest.fn() }));

const saved = defaultPreferences("synthetic");
const apply = jest.fn();
const actions = { apply, ownerChanged: jest.fn(), started: jest.fn(), finished: jest.fn() };
const reminders = jest.mocked(useReminders);
const enabled = { ...saved, enabled: true };

beforeEach(() => {
  jest.resetAllMocks();
  apply.mockResolvedValue(undefined);
  reminders.mockReturnValue({ preferences: saved, status: "off", ...actions });
});

async function openReminders() {
  const screen = await render(<ReminderSettings />);
  await fireEvent.press(screen.getByText("Reminders"));
  return screen;
}

it("counts active windows, expands times on demand and retains draft edits on collapse", async () => {
  const preferences = defaultPreferences("synthetic");
  preferences.enabled = true;
  preferences.windows[1].enabled = false;
  reminders.mockReturnValue({ preferences, status: "ready", ...actions });
  const screen = await render(<ReminderSettings />);
  expect(screen.getByText("2 times a day")).toBeTruthy();
  expect(screen.queryByText("Edit schedule")).toBeNull();
  await fireEvent.press(screen.getByText("Reminders"));
  expect(screen.getByText("Window 1 · 08:00 to 11:00")).toBeTruthy();
  expect(screen.queryByText(/Window 2/)).toBeNull();
  expect(screen.getByText("Quiet hours · 22:00 to 07:00")).toBeTruthy();
  await fireEvent.press(screen.getByText("Edit schedule"));
  await fireEvent.changeText(screen.getByLabelText("Window 1 start"), "0915");
  await fireEvent.press(screen.getByText("Reminders"));
  expect(screen.getByText("Unsaved changes")).toBeTruthy();
  await fireEvent.press(screen.getByText("Reminders"));
  expect(screen.getByLabelText("Window 1 start")).toHaveDisplayValue("09:15");
  expect(apply).not.toHaveBeenCalled();
});

it("only opts in on explicit save, retaining local times, quiet hours and the schedule seed", async () => {
  const screen = await openReminders();
  const setup = screen.getByRole("button", { name: "Set up reminders" });
  expect(setup).toHaveProp("accessibilityState", expect.objectContaining({ expanded: false }));
  expect(screen.queryByLabelText("Window 1 start")).toBeNull();
  await fireEvent.press(setup);
  expect(screen.getAllByRole("switch")).toHaveLength(3);
  expect(screen.getByLabelText("Window 1 start")).toHaveDisplayValue("08:00");
  await fireEvent.changeText(screen.getByLabelText("Window 1 start"), "0930");
  await fireEvent.changeText(screen.getByLabelText("Quiet hours end"), "08:15");
  await fireEvent(screen.getByRole("switch", { name: "Window 3" }), "valueChange", false);
  expect(screen.queryByLabelText("Window 3 start")).toBeNull();
  expect(apply).not.toHaveBeenCalled();
  await fireEvent.press(screen.getByText("Turn on reminders"));
  expect(apply).toHaveBeenCalledTimes(1);
  expect(apply).toHaveBeenCalledWith({
    ...enabled,
    windows: [
      { ...saved.windows[0], start: "09:30" },
      saved.windows[1],
      { ...saved.windows[2], enabled: false }
    ],
    quietEnd: "08:15"
  });
  expect(screen.queryByLabelText("Window 1 start")).toBeNull();
});

it("prevents overlapping windows and discards edits on cancel", async () => {
  const screen = await openReminders();
  await fireEvent.press(screen.getByText("Set up reminders"));
  await fireEvent.changeText(screen.getByLabelText("Window 1 end"), "1300");
  expect(screen.getByRole("alert")).toHaveTextContent(/overlap/);
  expect(screen.getByRole("button", { name: "Turn on reminders" })).toBeDisabled();
  await fireEvent.press(screen.getByText("Cancel changes"));
  await fireEvent.press(screen.getByText("Set up reminders"));
  expect(screen.getByLabelText("Window 1 end")).toHaveDisplayValue("11:00");
  expect(apply).not.toHaveBeenCalled();
});

it("disabling a window discards incomplete input for that window", async () => {
  const screen = await openReminders();
  await fireEvent.press(screen.getByText("Set up reminders"));
  await fireEvent.changeText(screen.getByLabelText("Window 1 end"), "");
  expect(screen.getByRole("button", { name: "Turn on reminders" })).toBeDisabled();
  await fireEvent(screen.getByRole("switch", { name: "Window 1" }), "valueChange", false);
  await fireEvent.press(screen.getByText("Turn on reminders"));
  expect(apply.mock.calls[0][0].windows[0]).toEqual({ ...saved.windows[0], enabled: false });
});

it("allows immediate opt-out even with invalid unsaved edits", async () => {
  reminders.mockReturnValue({ preferences: enabled, status: "ready", ...actions });
  const screen = await openReminders();
  await fireEvent.press(screen.getByText("Edit schedule"));
  await fireEvent.changeText(screen.getByLabelText("Quiet hours start"), "2500");
  expect(screen.getByRole("button", { name: "Save schedule" })).toBeDisabled();
  await fireEvent.press(screen.getByText("Turn off reminders"));
  expect(apply).toHaveBeenCalledWith(saved);
});

it("keeps a failed edit for retry without showing private errors", async () => {
  apply.mockRejectedValueOnce(new Error("private details"));
  reminders.mockReturnValue({ preferences: enabled, status: "ready", ...actions });
  const screen = await openReminders();
  await fireEvent.press(screen.getByText("Edit schedule"));
  await fireEvent.changeText(screen.getByLabelText("Window 2 end"), "1615");
  await fireEvent.press(screen.getByText("Save schedule"));
  expect(screen.getByRole("alert")).toHaveTextContent(/Could not save/);
  expect(screen.queryByText(/private details/)).toBeNull();
  expect(screen.getByLabelText("Window 2 end")).toHaveDisplayValue("16:15");
  await fireEvent.press(screen.getByText("Save schedule"));
  expect(apply).toHaveBeenCalledTimes(2);
  expect(screen.queryByRole("alert")).toBeNull();
});

it("offers app settings on permission errors and keeps the draft for retry", async () => {
  const open = jest.spyOn(Linking, "openSettings").mockResolvedValue(undefined);
  try {
    apply.mockRejectedValueOnce(new ReminderSetupError("permission"));
    const screen = await openReminders();
    await fireEvent.press(screen.getByText("Set up reminders"));
    await fireEvent.changeText(screen.getByLabelText("Window 1 start"), "0900");
    await fireEvent.press(screen.getByText("Turn on reminders"));
    expect(screen.getByRole("alert")).toHaveTextContent(/notification access/);
    expect(open).not.toHaveBeenCalled();
    await fireEvent.press(screen.getByText("Open app settings"));
    expect(open).toHaveBeenCalledTimes(1);
    expect(screen.getByLabelText("Window 1 start")).toHaveDisplayValue("09:00");
    await fireEvent.press(screen.getByText("Turn on reminders"));
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.queryByText("Open app settings")).toBeNull();
  } finally {
    open.mockRestore();
  }
});

it.each([
  ["denied", /Notifications are blocked/],
  ["unsupported", /unavailable here/],
  ["loading", /Checking reminders/],
  ["error", /Could not confirm your schedule/],
  ["syncPending", /Reconnect to sync/]
] as const)("explains %s without prompting for permission", async (status, text) => {
  reminders.mockReturnValue({ preferences: saved, status, ...actions });
  const screen = await render(<ReminderSettings />);
  expect(screen.getByText(text)).toBeTruthy();
  if (status === "unsupported") expect(screen.queryByText("Set up reminders")).toBeNull();
  expect(apply).not.toHaveBeenCalled();
});
