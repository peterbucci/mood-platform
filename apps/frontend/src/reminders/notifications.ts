import * as Notifications from "expo-notifications";
import { Platform } from "react-native";

import type { NotificationDriver } from "./model";

const prefix = "mood-check-in-";
const channelId = "check-ins";
const idFor = (promptId: string) => prefix + promptId;
const promptOf = (identifier: string) =>
  identifier.startsWith(prefix) ? identifier.slice(prefix.length) : null;

export const notificationDriver: NotificationDriver = {
  async authorized(request) {
    if (Platform.OS === "android") {
      const channel = await Notifications.setNotificationChannelAsync(channelId, {
        name: "Check-ins",
        importance: Notifications.AndroidImportance.DEFAULT,
        lockscreenVisibility: Notifications.AndroidNotificationVisibility.PRIVATE
      });
      if (channel?.importance === Notifications.AndroidImportance.NONE) return false;
    }
    const current = await Notifications.getPermissionsAsync();
    if (!current.granted && current.canAskAgain && request) {
      return (await Notifications.requestPermissionsAsync()).granted;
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
  const tapped = (response: Notifications.NotificationResponse) => {
    const id = promptOf(response.notification.request.identifier);
    if (!id || response.actionIdentifier !== Notifications.DEFAULT_ACTION_IDENTIFIER) return;
    open(id);
    Notifications.clearLastNotificationResponse();
  };
  const response = Notifications.addNotificationResponseReceivedListener(tapped);
  const launch = Notifications.getLastNotificationResponse();
  if (launch) tapped(launch);
  return () => {
    received.remove();
    response.remove();
    Notifications.setNotificationHandler(null);
  };
}
