import { isRunningInExpoGo } from "expo";
import * as Notifications from "expo-notifications";
import { Platform } from "react-native";

import { type NotificationDriver, ReminderSetupError } from "./model";

const prefix = "mood-check-in-";
const channelId = "check-ins";
const idFor = (promptId: string) => prefix + promptId;
const promptOf = (identifier: string) =>
  typeof identifier === "string" && identifier.startsWith(prefix)
    ? identifier.slice(prefix.length)
    : null;

function tappedId(response: Notifications.NotificationResponse | null) {
  if (response?.actionIdentifier !== Notifications.DEFAULT_ACTION_IDENTIFIER) return null;
  const id = promptOf(response.notification?.request?.identifier);
  return id?.trim() ? id : null;
}

export function lastReminderId(): string | null {
  if (Platform.OS === "web") return null;
  try {
    return tappedId(Notifications.getLastNotificationResponse());
  } catch {
    // The app still supports personal check-ins without native notifications.
    return null;
  }
}

async function androidChannel() {
  try {
    return await Notifications.setNotificationChannelAsync(channelId, {
      name: "Check-ins",
      importance: Notifications.AndroidImportance.DEFAULT,
      lockscreenVisibility: Notifications.AndroidNotificationVisibility.PRIVATE
    });
  } catch {
    const existing = await Notifications.getNotificationChannelAsync(channelId).catch(() => null);
    // Expo Go 58 can throw on both channel calls (expo/expo#53907). Keep the same
    // trigger ID so Android honors an existing channel and only falls back if absent.
    if (!existing && !isRunningInExpoGo()) throw new ReminderSetupError("channel");
    return existing;
  }
}

export const notificationDriver: NotificationDriver = {
  async authorized(request) {
    const android = Platform.OS === "android";
    if (android && (await androidChannel())?.importance === Notifications.AndroidImportance.NONE)
      return false;
    const current = await Notifications.getPermissionsAsync();
    if (!current.granted && current.canAskAgain && request) {
      try {
        return (await Notifications.requestPermissionsAsync(android ? { android: {} } : undefined))
          .granted;
      } catch {
        // The permission dialog can interrupt the app. Never issue a second prompt.
        const latest = await Notifications.getPermissionsAsync();
        if (!latest.granted && latest.canAskAgain) throw new ReminderSetupError("permission");
        return latest.granted;
      }
    }
    return current.granted;
  },
  async pending() {
    const pending = await Notifications.getAllScheduledNotificationsAsync();
    return pending.flatMap(({ identifier }) => {
      const id = promptOf(identifier);
      return id ? [id] : [];
    });
  },
  async schedule(event) {
    await Notifications.scheduleNotificationAsync({
      identifier: idFor(event.prompt_id),
      content: { title: "A quick reminder", body: "Take a moment when you’re ready." },
      trigger: {
        type: Notifications.SchedulableTriggerInputTypes.DATE,
        date: new Date(event.scheduled_at),
        channelId
      }
    });
  },
  cancel: (id) => Notifications.cancelScheduledNotificationAsync(idFor(id))
};

export function observeReminders(
  open: (id: string) => void,
  delivery: (id: string, date: string) => void
) {
  Notifications.setNotificationHandler({
    handleNotification: async (notification) => {
      const ours = !!promptOf(notification.request.identifier);
      return {
        shouldShowBanner: ours,
        shouldShowList: ours,
        shouldPlaySound: false,
        shouldSetBadge: false
      };
    }
  });
  const received = Notifications.addNotificationReceivedListener((notification) => {
    const id = promptOf(notification.request.identifier);
    const at = new Date(notification.date);
    if (id && Number.isFinite(at.getTime()) && notification.date > 0)
      delivery(id, at.toISOString());
  });
  let active = true;
  const tapped = (id: string | null) => {
    if (!active || !id) return;
    open(id);
    // A delayed callback must not clear a newer tap waiting in Expo.
    if (lastReminderId() !== id) return;
    try {
      Notifications.clearLastNotificationResponse();
    } catch {
      // The provider still suppresses duplicate callbacks in this session.
    }
  };
  const response = Notifications.addNotificationResponseReceivedListener((event) =>
    tapped(tappedId(event))
  );
  // Subscribe first. Only the surviving effect should consume a queued tap on a Strict Mode remount.
  void Promise.resolve().then(() => {
    if (active) tapped(lastReminderId());
  });
  return () => {
    active = false;
    received.remove();
    response.remove();
    Notifications.setNotificationHandler(null);
  };
}
