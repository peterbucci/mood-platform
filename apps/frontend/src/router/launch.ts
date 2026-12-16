import type { InitialState } from "@react-navigation/native";
import { Linking, Platform } from "react-native";

import { readLaunchReminder } from "../reminders/launch";
import { lastReminderId } from "../reminders/notifications";
import { defaultStart, type StartDestination } from "./destinations";
import { readStart } from "./startPreference";

export const prefixes = ["mood-platform://", "http://localhost:19006/"];

async function incomingLink(): Promise<string | undefined> {
  // React Navigation reads the location itself on web. Leave explicit paths in its hands.
  if (Platform.OS === "web") {
    const path = typeof window === "undefined" ? undefined : window.location?.pathname;
    return path === "/" ? undefined : path;
  }

  // Match React Navigation's bounded wait for Android intents that never resolve.
  let timeout: ReturnType<typeof setTimeout> | undefined;
  try {
    const url = await Promise.race([
      Linking.getInitialURL(),
      new Promise<null>((resolve) => {
        timeout = setTimeout(() => resolve(null), 150);
      })
    ]);
    if (!url) return;
    // Launching the app with just the scheme or host is an ordinary open.
    const linked = prefixes.some(
      (prefix) => url.startsWith(prefix) && /^\/*[^/?#]/.test(url.slice(prefix.length))
    );
    return linked ? url : undefined;
  } catch {
    // A failed OS lookup must not block the reminder or the saved screen.
    return;
  } finally {
    clearTimeout(timeout);
  }
}

export type Launch = {
  start: StartDestination;
  url?: string;
  consumedId?: string;
  initialState?: InitialState;
};

export async function resolveLaunch(): Promise<Launch> {
  const url = await incomingLink();
  if (url) {
    // An old notification response must not navigate over an intentionally opened link.
    return { start: defaultStart, url, consumedId: lastReminderId() ?? undefined };
  }

  const { id, params } = await readLaunchReminder();
  const start = params
    ? "QuickCapture"
    : await readStart().catch<StartDestination>(() => defaultStart);
  if (start !== "QuickCapture") return { start, consumedId: id };

  // A real back stack lets both the form and the Android Back button return to Diary.
  return {
    start: defaultStart,
    consumedId: id,
    initialState: {
      index: 1,
      routes: [{ name: defaultStart }, { name: "QuickCapture", params }]
    }
  };
}
