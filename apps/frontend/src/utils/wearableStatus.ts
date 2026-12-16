import type { WearableStatus } from "../api/wearables";

export const wearableCopy: Record<WearableStatus, { title: string; message: string }> = {
  disconnected: {
    title: "Disconnected",
    message: "You can check in and read your diary without connecting a wearable."
  },
  migration_required: {
    title: "Reconnect later",
    message:
      "Fitbit sync has ended. You can still check in and see past entries. When Google Health is available, you'll need to grant access again."
  },
  invalid_settings: {
    title: "Setup needed",
    message:
      "Google Health needs a change to your diary server's settings. You can still check in and read your diary."
  },
  demo: {
    title: "Demo",
    message: "This demo uses sample data. It does not read from your wearable."
  },
  connected: {
    title: "Connected",
    message: "You can save a check-in even when your wearable hasn't synced yet."
  }
};
