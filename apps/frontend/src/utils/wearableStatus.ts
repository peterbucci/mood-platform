import { readings, type ReadingSync, type WearableStatus } from "../api/wearables";
import { formatTimestamp } from "./featureFormatting";

type Copy = { title: string; message: string; action?: string };

const offline = {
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

function labels(names: readonly string[]): string {
  return names.map((name) => (name === "heart_rate" ? "heart rate" : name)).join(" and ");
}

const syncLabels: Record<ReadingSync["status"], string> = {
  ok: "Up to date",
  stale: "Out of date",
  absent: "No new readings",
  pending: "Waiting for first sync",
  denied: "No permission",
  unsupported: "Not supported",
  error: "Sync failed"
};

export function syncRow(reading: ReadingSync) {
  const { status, last_success_at, latest_reading_at } = reading;
  const description = [
    last_success_at && `Last successful sync ${formatTimestamp(last_success_at)}`,
    latest_reading_at && `Latest reading ${formatTimestamp(latest_reading_at)}`
  ]
    .filter(Boolean)
    .join("\n");
  return { value: syncLabels[status], description };
}

export function wearableCopy(connection: WearableStatus): Copy {
  if (!connection.google_health) return offline[connection.status];
  const imports = connection.sync
    ? "Allowed readings sync automatically."
    : "This diary can’t import readings yet.";
  switch (connection.status) {
    case "connected":
      return {
        title: "Connected to Google Health",
        message: "You’ve allowed this diary to read steps, heart rate and sleep. " + imports
      };
    case "partial": {
      const missing = readings.filter((name) => !connection.granted.includes(name));
      return {
        title: "Some permissions granted",
        message: `You’ve allowed access to ${labels(connection.granted)}. You haven’t allowed access to ${labels(missing)}. ${imports}`,
        action: "Review permissions"
      };
    }
    case "denied":
      return {
        title: "Access declined",
        message:
          "No readings were approved. You can try again or keep using your diary without a watch.",
        action: "Try again"
      };
    case "migration_required":
      return {
        title: "Reconnect with Google Health",
        message:
          "Fitbit access has ended. Your past entries are safe. Give Google Health permission to reconnect.",
        action: "Reconnect Google Health"
      };
    case "reconnect_required":
      return {
        title: "Reconnect needed",
        message:
          "Google Health access has ended. Give permission again to reconnect. Your diary still works.",
        action: "Reconnect Google Health"
      };
    case "disconnected":
      return {
        title: "Disconnected",
        message: "Google Health is optional. You can check in without a watch.",
        action: "Connect Google Health"
      };
  }
}
