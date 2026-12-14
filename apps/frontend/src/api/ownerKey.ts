import * as SecureStore from "expo-secure-store";
import { Platform } from "react-native";

import { API_BASE_URL } from "../config/env";
import { createApiError } from "./errors";

const STORAGE_KEY = "mood.owner.v1";
let webKey: string | null = null;

export function validOwnerKey(key: unknown): key is string {
  return typeof key === "string" && /^[A-Za-z0-9_-]{32,128}$/.test(key);
}

export async function readOwnerKey(): Promise<string | null> {
  if (Platform.OS === "web") return webKey;
  try {
    const item = await SecureStore.getItemAsync(STORAGE_KEY);
    if (!item) return null;
    const stored = JSON.parse(item);
    // Never forward a previously enrolled key after changing the API server.
    return stored?.server === API_BASE_URL && validOwnerKey(stored.key) ? stored.key : null;
  } catch {
    throw createApiError({ message: "Unable to read owner access. Check Settings." });
  }
}

export async function saveVerifiedKey(key: string): Promise<void> {
  if (Platform.OS === "web") {
    webKey = key;
    return;
  }
  try {
    await SecureStore.setItemAsync(STORAGE_KEY, JSON.stringify({ server: API_BASE_URL, key }), {
      keychainAccessible: SecureStore.WHEN_UNLOCKED_THIS_DEVICE_ONLY
    });
  } catch {
    throw createApiError({ message: "Unable to save the owner key on this device." });
  }
}

export async function forgetOwnerKey(): Promise<void> {
  if (Platform.OS === "web") {
    webKey = null;
    return;
  }
  try {
    await SecureStore.deleteItemAsync(STORAGE_KEY);
  } catch {
    throw createApiError({ message: "Unable to remove the owner key from this device." });
  }
}
