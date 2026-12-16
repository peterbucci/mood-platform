import * as SecureStore from "expo-secure-store";
import { Platform } from "react-native";

import { resolveStart } from "./destinations";
import { readStart, saveStart } from "./startPreference";

jest.mock("expo-secure-store", () => ({
  getItemAsync: jest.fn(),
  setItemAsync: jest.fn(),
  WHEN_UNLOCKED_THIS_DEVICE_ONLY: 6
}));

const platform = Platform.OS;
const original = Object.getOwnPropertyDescriptor(globalThis, "localStorage");
const key = "mood.start.v1";

afterEach(() => {
  jest.resetAllMocks();
  Object.assign(Platform, { OS: platform });
  if (original) Object.defineProperty(globalThis, "localStorage", original);
  else Reflect.deleteProperty(globalThis, "localStorage");
});

it("accepts only stable launch routes, never labels, obsolete tabs or detail paths", () => {
  for (const value of ["Diary", "Dashboard", "Health", "Settings", "QuickCapture"]) {
    expect(resolveStart(value)).toBe(value);
  }
  for (const value of [
    null,
    undefined,
    "",
    false,
    4,
    {},
    ["Settings"],
    "Trends",
    "Check in",
    "Requests",
    "Features",
    "FeatureDetail",
    "DiaryEntry",
    "diary/one",
    '{"name":"Settings"}'
  ]) {
    expect(resolveStart(value)).toBe("Diary");
  }
});

it("uses the device-only store for the route name and never rewrites a fallback on read", async () => {
  jest
    .mocked(SecureStore.getItemAsync)
    .mockResolvedValueOnce("Requests")
    .mockResolvedValueOnce("Dashboard");
  expect(await readStart()).toBe("Diary");
  expect(await readStart()).toBe("Dashboard");
  expect(SecureStore.getItemAsync).toHaveBeenCalledWith(key);
  expect(SecureStore.setItemAsync).not.toHaveBeenCalled();
  await saveStart("QuickCapture");
  expect(SecureStore.setItemAsync).toHaveBeenCalledWith(key, "QuickCapture", {
    keychainAccessible: SecureStore.WHEN_UNLOCKED_THIS_DEVICE_ONLY
  });
});

it("stores only the route name on web and recovers if a browser blocks a write", async () => {
  Object.assign(Platform, { OS: "web" });
  const storage = new Map<string, string>();
  const setItem = jest.fn((name: string, value: string) => storage.set(name, value));
  Object.defineProperty(globalThis, "localStorage", {
    configurable: true,
    value: { getItem: (name: string) => storage.get(name) ?? null, setItem }
  });
  expect(await readStart()).toBe("Diary");
  await saveStart("Dashboard");
  expect([...storage]).toEqual([[key, "Dashboard"]]);
  setItem.mockImplementationOnce(() => {
    throw new Error("Storage disabled");
  });
  await expect(saveStart("Health")).rejects.toThrow("Storage disabled");
  expect(await readStart()).toBe("Dashboard");
  await saveStart("Health");
  expect(await readStart()).toBe("Health");
  expect(SecureStore.getItemAsync).not.toHaveBeenCalled();
  expect(SecureStore.setItemAsync).not.toHaveBeenCalled();
});
