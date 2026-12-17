import { Platform } from "react-native";

const API_BASE_URL_ENV_KEY = "EXPO_PUBLIC_API_BASE_URL";
const DEMO_ENV_KEY = "EXPO_PUBLIC_DIARY_DEMO";

function validateBaseUrl(rawValue: string | undefined): string {
  const value = rawValue?.trim();
  if (!value) {
    throw new Error(
      `Missing ${API_BASE_URL_ENV_KEY}. Set the API server URL before starting Expo.`
    );
  }

  let url: URL;
  try {
    url = new URL(value);
  } catch {
    throw new Error(`${API_BASE_URL_ENV_KEY} must be a valid absolute URL.`);
  }

  const local =
    ["localhost", "127.0.0.1", "[::1]"].includes(url.hostname) ||
    (Platform.OS === "android" && url.hostname === "10.0.2.2");
  if (url.protocol !== "https:" && !(url.protocol === "http:" && local)) {
    throw new Error(`${API_BASE_URL_ENV_KEY} requires HTTPS outside local development.`);
  }
  if (url.username || url.password || /[?#]/.test(value)) {
    throw new Error(`${API_BASE_URL_ENV_KEY} cannot include credentials, a query or a fragment.`);
  }
  return url.href.replace(/\/+$/, "");
}

// Metro only inlines public environment variables accessed with static dot notation.
// Jest injects the test URL after Babel has transformed the module.
const server =
  process.env.NODE_ENV === "test"
    ? process.env[API_BASE_URL_ENV_KEY]
    : process.env.EXPO_PUBLIC_API_BASE_URL;
export const API_BASE_URL = validateBaseUrl(server);

// Only the separate loopback web build can use the synthetic diary proxy.
export const DIARY_DEMO =
  (process.env.NODE_ENV === "test"
    ? process.env[DEMO_ENV_KEY]
    : process.env.EXPO_PUBLIC_DIARY_DEMO) === "1";
if (DIARY_DEMO) {
  const origin = "http://127.0.0.1:8095";
  if (
    Platform.OS !== "web" ||
    globalThis.location?.origin !== origin ||
    API_BASE_URL !== `${origin}/api`
  ) {
    throw new Error(`The diary demo must run at ${origin} with its own local API.`);
  }
}
