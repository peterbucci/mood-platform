import { Linking, Platform } from "react-native";

import { resolveLaunch } from "./launch";
import { readStart } from "./startPreference";

jest.mock("../reminders/launch", () => ({ readLaunchReminder: async () => ({}) }));
jest.mock("../reminders/notifications", () => ({ lastReminderId: () => null }));
jest.mock("./startPreference", () => ({ readStart: jest.fn() }));

const platform = Platform.OS;
const location = Object.getOwnPropertyDescriptor(window, "location");

beforeEach(() => {
  jest.mocked(readStart).mockReset().mockResolvedValue("Dashboard");
});

afterEach(() => {
  jest.useRealTimers();
  jest.restoreAllMocks();
  Object.assign(Platform, { OS: platform });
  if (location) Object.defineProperty(window, "location", location);
  else Reflect.deleteProperty(window, "location");
});

it("restores the browser start screen only for a root path", async () => {
  Object.assign(Platform, { OS: "web" });
  const address = { pathname: "/diary/one" };
  Object.defineProperty(window, "location", { configurable: true, value: address });
  expect(await resolveLaunch()).toMatchObject({ url: "/diary/one" });
  expect(readStart).not.toHaveBeenCalled();
  address.pathname = "/";
  expect(await resolveLaunch()).toMatchObject({ start: "Dashboard" });
});

it.each([
  "mood-platform://",
  "http://localhost:19006/",
  "http://localhost:190060/health",
  "exp://localhost:8082"
])("treats %s as an ordinary launch", async (url) => {
  jest.spyOn(Linking, "getInitialURL").mockResolvedValue(url);
  expect(await resolveLaunch()).toMatchObject({ start: "Dashboard" });
});

it("can still launch if the OS rejects or never resolves the initial link", async () => {
  jest.useFakeTimers();
  jest
    .spyOn(Linking, "getInitialURL")
    .mockRejectedValueOnce(new Error("Unavailable"))
    .mockReturnValueOnce(new Promise(() => {}));
  expect(await resolveLaunch()).toMatchObject({ start: "Dashboard" });
  const pending = resolveLaunch();
  jest.advanceTimersByTime(150);
  expect(await pending).toMatchObject({ start: "Dashboard" });
});
