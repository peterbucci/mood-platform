import { act, fireEvent, render } from "@testing-library/react-native";
import * as SecureStore from "expo-secure-store";

import StartScreenSetting from "./StartScreenSetting";

jest.mock("@react-navigation/native", () => ({
  useFocusEffect: (effect: () => void) => require("react").useEffect(effect, [effect])
}));
jest.mock("expo-secure-store", () => ({
  getItemAsync: jest.fn(),
  setItemAsync: jest.fn(),
  WHEN_UNLOCKED_THIS_DEVICE_ONLY: 6
}));

const read = jest.mocked(SecureStore.getItemAsync);
const save = jest.mocked(SecureStore.setItemAsync);

beforeEach(() => {
  jest.resetAllMocks();
  let value: string | null = null;
  read.mockImplementation(async () => value);
  save.mockImplementation(async (_key, name) => {
    value = name;
  });
});

it("summarizes the choice, saves each route automatically and restores it on return", async () => {
  const screen = await render(<StartScreenSetting />);
  const heading = await screen.findByRole("button", {
    name: "Start screen, Diary",
    expanded: false
  });
  expect(screen.queryByRole("radio")).toBeNull();
  await fireEvent.press(heading);
  expect(screen.getAllByRole("radio")).toHaveLength(5);
  await fireEvent.press(screen.getByRole("radio", { name: "Diary", checked: true }));
  expect(save).not.toHaveBeenCalled();

  for (const label of ["Trends", "Health", "Settings", "Diary", "Check in"]) {
    await fireEvent.press(screen.getByRole("radio", { name: label, checked: false }));
    expect(screen.getByRole("radio", { checked: true })).toHaveAccessibleName(label);
    expect(screen.getByRole("button", { name: `Start screen, ${label}` })).toBeTruthy();
  }
  expect(save.mock.calls.map(([, name]) => name)).toEqual([
    "Dashboard",
    "Health",
    "Settings",
    "Diary",
    "QuickCapture"
  ]);
  await screen.unmount();
  const reopened = await render(<StartScreenSetting />);
  expect(
    await reopened.findByRole("button", { name: "Start screen, Check in", expanded: false })
  ).toBeTruthy();
});

it.each(["Requests", "Features", "unknown"])(
  "defaults to Diary for %s without rewriting storage",
  async (oldName) => {
    read.mockResolvedValueOnce(oldName);
    const screen = await render(<StartScreenSetting />);
    await fireEvent.press(await screen.findByRole("button", { name: "Start screen, Diary" }));
    expect(screen.getByRole("radio", { checked: true })).toHaveAccessibleName("Diary");
    expect(screen.queryByText(oldName)).toBeNull();
    expect(save).not.toHaveBeenCalled();
  }
);

it("lets the owner retry an unreadable preference before changing it", async () => {
  read.mockRejectedValueOnce(new Error("Internal error")).mockResolvedValueOnce("Health");
  const screen = await render(<StartScreenSetting />);
  await fireEvent.press(await screen.findByText("Could not load your choice"));
  expect(screen.queryByRole("radio")).toBeNull();
  await fireEvent.press(screen.getByText("Try again"));
  expect(await screen.findByRole("radio", { name: "Health", checked: true })).toBeTruthy();
  expect(save).not.toHaveBeenCalled();
});

it("keeps the last saved screen after a failed write and lets the owner retry", async () => {
  read.mockResolvedValueOnce("Dashboard");
  save.mockRejectedValueOnce(new Error("Internal error"));
  const screen = await render(<StartScreenSetting />);
  await fireEvent.press(await screen.findByText("Trends"));
  await fireEvent.press(screen.getByRole("radio", { name: "Diary" }));
  expect(await screen.findByRole("alert")).toHaveTextContent(/Could not save your choice/);
  expect(screen.getByRole("radio", { checked: true })).toHaveAccessibleName("Trends");
  expect(screen.queryByText("Internal error")).toBeNull();
  await fireEvent.press(screen.getByRole("radio", { name: "Diary" }));
  expect(screen.queryByRole("alert")).toBeNull();
  expect(screen.getByRole("radio", { checked: true })).toHaveAccessibleName("Diary");
  expect(save).toHaveBeenCalledTimes(2);
});

it("blocks duplicate taps and waits for an unfinished save when Settings reopens", async () => {
  let finish!: () => void;
  save.mockImplementationOnce(
    (_key, name) =>
      new Promise<void>((resolve) => {
        finish = () => {
          read.mockResolvedValue(name);
          resolve();
        };
      })
  );
  const screen = await render(<StartScreenSetting />);
  await fireEvent.press(await screen.findByText("Diary"));
  await fireEvent.press(screen.getByRole("radio", { name: "Health" }));
  expect(screen.getByRole("radio", { name: "Health" })).toBeDisabled();
  await fireEvent.press(screen.getByRole("radio", { name: "Health" }));
  expect(save).toHaveBeenCalledTimes(1);
  await screen.unmount();
  const reopened = await render(<StartScreenSetting />);
  expect(reopened.queryByText("Diary")).toBeNull();
  await act(async () => finish());
  expect(await reopened.findByRole("button", { name: "Start screen, Health" })).toBeTruthy();
});
