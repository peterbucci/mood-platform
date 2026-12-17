import { readings, type ReadingSync, type SetupIssue, type WearableStatus } from "../api/wearables";
import { formatTimestamp } from "./featureFormatting";

type Copy = { title: string; message: string; action?: string; warning?: boolean };

// Only local wording reaches the screen. Server values and validation messages stay private.
export const setupGuidance: Record<SetupIssue, string> = {
  client_id: "Check the Google client ID for the web application.",
  client_secret: "Check the client secret for the Google web application.",
  redirect_uri: "Check that the callback address matches the one registered with Google.",
  encryption_key: "Check the diary’s original encryption key. Keep the same key on upgrades.",
  sync: "Set automatic sync to true or false.",
  time_zone: "Choose a valid time zone for sleep readings, such as America/New_York."
};

const offline = {
  disconnected: {
    title: "Disconnected",
    message:
      "You can check in and read your diary without connecting a wearable. To connect a watch, first enable Google Health on the diary server."
  },
  migration_required: {
    title: "Reconnect later",
    message:
      "Fitbit sync has ended. You can still check in and see past entries. When Google Health is available, you'll need to grant access again."
  },
  invalid_settings: {
    title: "Setup needed",
    message:
      "Google Health needs a change to your diary server's settings. You can still check in and read your diary.",
    warning: true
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

export function syncRow(reading: ReadingSync, granted: boolean) {
  const { status, last_success_at, latest_reading_at } = reading;
  if (status === "denied") {
    return granted
      ? { value: "Access blocked", description: "Google denied access. Review your permissions." }
      : { value: syncLabels.denied };
  }
  const description = [
    last_success_at
      ? `Last successful sync ${formatTimestamp(last_success_at)}`
      : status !== "pending" && "No successful sync yet",
    latest_reading_at && `Latest reading ${formatTimestamp(latest_reading_at)}`,
    reading.stale_reason === "reading" &&
      "The diary checked recently, but Google Health had no recent reading."
  ]
    .filter(Boolean)
    .join("\n");
  const value =
    status === "stale" && reading.stale_reason === "sync" ? "Sync overdue" : syncLabels[status];
  return { value, description };
}

// Only granted categories count. The summary shows the first applicable issue,
// while the expanded view explains each distinct problem once.
function concerns(rows: ReadingSync[]) {
  return new Set(rows.map((row) => (row.stale_reason === "sync" ? "overdue" : row.status)));
}

function syncSummary(states: ReturnType<typeof concerns>) {
  if (!states.size) return "Sync off";
  if (states.has("denied")) return "Check permissions";
  if (states.has("error")) return "Sync failed";
  if (states.has("overdue")) return "Sync overdue";
  if (states.has("stale")) return "Readings out of date";
  if (states.has("unsupported")) return "Unsupported readings";
  if (states.has("absent")) return "Missing readings";
  if (states.has("pending")) return "First sync pending";
  return "Up to date";
}

export function syncGuidance(rows: ReadingSync[]): string[] {
  const states = concerns(rows);
  const tips: string[] = [];
  if (states.has("error"))
    tips.push(
      "The diary will retry automatically. If sync keeps failing, check the server's internet connection."
    );
  if (states.has("overdue"))
    tips.push(
      "An overdue sync means the diary hasn't checked successfully in over an hour. Check that the server and sync worker are running."
    );
  if (states.has("stale") || states.has("absent"))
    tips.push(
      "For old or missing readings, sync your watch in its companion app and wait for the next import. A recorded zero counts as a reading."
    );
  if (states.has("unsupported"))
    tips.push("Check which readings your watch can share with Google Health.");
  if (states.has("pending"))
    tips.push("The first sync can take a few minutes. You can check in while you wait.");
  return tips;
}

export function wearableCopy(connection: WearableStatus): Copy {
  if (!connection.google_health) return offline[connection.status];
  switch (connection.status) {
    case "connected":
    case "partial": {
      const { sync, granted } = connection;
      const states = concerns(sync ? granted.map((name) => sync[name]) : []);
      const partial = connection.status === "partial";
      const summary = syncSummary(states);
      const missing = readings.filter((name) => !connection.granted.includes(name));
      const permission = partial
        ? `You’ve allowed access to ${labels(granted)}. You haven’t allowed access to ${labels(missing)}.`
        : "You've allowed this diary to read steps, heart rate and sleep from Google Health.";
      return {
        title: `${partial ? "Some permissions granted" : "Connected"} · ${summary}`,
        message: sync
          ? permission
          : permission +
            " Automatic sync is off. Turn it on at the diary server to receive readings.",
        action: partial || states.has("denied") ? "Review permissions" : undefined,
        warning:
          states.has("error") ||
          states.has("overdue") ||
          states.has("stale") ||
          states.has("denied")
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
        warning: true,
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
