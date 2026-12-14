import * as SecureStore from "expo-secure-store";
import { Platform } from "react-native";

import { API_BASE_URL } from "../config/env";
import { apiDelete, apiGet, apiPost, verifyAndSaveOwnerKey } from "./client";
import { forgetOwnerKey, readOwnerKey } from "./ownerKey";

jest.mock("expo-secure-store", () => ({
  getItemAsync: jest.fn(),
  setItemAsync: jest.fn(),
  deleteItemAsync: jest.fn(),
  WHEN_UNLOCKED_THIS_DEVICE_ONLY: 6
}));

const key = "z".repeat(42);
const saved = JSON.stringify({ server: API_BASE_URL, key });
const request = jest.fn();
const originalFetch = global.fetch;
const originalPlatform = Platform.OS;

beforeEach(() => {
  jest.resetAllMocks();
  global.fetch = request;
  request.mockResolvedValue({ status: 204, ok: true, text: async () => "" });
  jest.mocked(SecureStore.getItemAsync).mockResolvedValue(saved);
});

afterEach(() => {
  global.fetch = originalFetch;
  Object.assign(Platform, { OS: originalPlatform });
});

it("verifies a replacement key before saving and binds it to this server", async () => {
  const replacement = "r".repeat(40);
  await verifyAndSaveOwnerKey(replacement);
  const [url, init] = request.mock.calls[0];
  expect(url).toBe(`${API_BASE_URL}/owner/session`);
  expect(init.method).toBe("GET");
  expect(init.headers.get("Authorization")).toBe(`Bearer ${replacement}`);
  expect(SecureStore.setItemAsync).toHaveBeenCalledWith(
    "mood.owner.v1",
    JSON.stringify({ server: API_BASE_URL, key: replacement }),
    { keychainAccessible: SecureStore.WHEN_UNLOCKED_THIS_DEVICE_ONLY }
  );
  await forgetOwnerKey();
  expect(SecureStore.deleteItemAsync).toHaveBeenCalledWith("mood.owner.v1");
});

it("sends credentials only in protected requests and rejects redirects", async () => {
  await apiGet("/diary");
  await apiPost("/diary", { energy: 4 });
  await apiDelete("/diary/example");
  for (const [url, init] of request.mock.calls) {
    expect(url).not.toContain(key);
    expect(init.headers.get("Authorization")).toBe(`Bearer ${key}`);
    expect(init.redirect).toBe("error");
    expect(init.credentials).toBe("omit");
  }
  request.mockResolvedValueOnce({ status: 204, redirected: true });
  await expect(verifyAndSaveOwnerKey(key)).rejects.toThrow("without a redirect");
  expect(SecureStore.setItemAsync).not.toHaveBeenCalled();
  await apiGet("/health/live");
  expect(request.mock.calls[4][1].headers.has("Authorization")).toBe(false);
});

it("blocks access when the key is missing or is for a different server", async () => {
  jest.mocked(SecureStore.getItemAsync)
    .mockResolvedValueOnce(null)
    .mockResolvedValueOnce(JSON.stringify({ server: "https://another.example.test", key }));
  await expect(apiGet("/diary")).rejects.toMatchObject({ status: 401 });
  await expect(apiGet("/diary")).rejects.toMatchObject({ status: 401 });
  await expect(verifyAndSaveOwnerKey("short")).rejects.toThrow("generated on your server");
  expect(request).not.toHaveBeenCalled();
});

it("preserves the previous credential if the server rejects a replacement", async () => {
  request.mockResolvedValueOnce({ status: 401, text: async () => key });
  await expect(verifyAndSaveOwnerKey("v".repeat(42))).rejects.toMatchObject({
    status: 401,
    message: "Owner key rejected. Update it in Settings.",
    details: undefined
  });
  expect(SecureStore.setItemAsync).not.toHaveBeenCalled();
  expect(SecureStore.deleteItemAsync).not.toHaveBeenCalled();
});

it("keeps the key in memory on web", async () => {
  Object.assign(Platform, { OS: "web" });
  await verifyAndSaveOwnerKey(key);
  await expect(readOwnerKey()).resolves.toBe(key);
  await forgetOwnerKey();
  await expect(readOwnerKey()).resolves.toBeNull();
  expect(SecureStore.getItemAsync).not.toHaveBeenCalled();
  expect(SecureStore.setItemAsync).not.toHaveBeenCalled();
  expect(SecureStore.deleteItemAsync).not.toHaveBeenCalled();
});
