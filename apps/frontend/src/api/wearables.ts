import { apiGet, apiPost } from "./client";
import { createApiError } from "./errors";

export const readings = ["steps", "heart_rate", "sleep"] as const;
type Reading = (typeof readings)[number];
const setupIssues = [
  "client_id",
  "client_secret",
  "redirect_uri",
  "encryption_key",
  "sync",
  "time_zone"
] as const;
export type SetupIssue = (typeof setupIssues)[number];
const syncStates = ["ok", "absent", "denied", "unsupported", "error", "pending", "stale"] as const;
export type ReadingSync = {
  last_success_at?: string | null;
  latest_reading_at?: string | null;
} & (
  | { status: "stale"; stale_reason?: "reading" | "sync" }
  | { status: Exclude<(typeof syncStates)[number], "stale">; stale_reason?: never }
);
export type WatchSync = Record<Reading, ReadingSync>;

type OfflineStatus =
  | "disconnected"
  | "migration_required"
  | "invalid_settings"
  | "demo"
  | "connected";

export type WearableStatus =
  | { google_health?: false; status: OfflineStatus; setup_issues?: never }
  | { google_health?: false; status: "invalid_settings"; setup_issues: SetupIssue[] }
  | {
      google_health: true;
      status:
        | "disconnected"
        | "migration_required"
        | "connected"
        | "partial"
        | "denied"
        | "reconnect_required";
      granted: Reading[];
      sync?: WatchSync;
    };

function invalidStatus(): never {
  throw createApiError({ message: "Invalid wearable status." });
}

function time(value: unknown) {
  if (value == null) return null;
  if (
    typeof value !== "string" ||
    !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})$/.test(value) ||
    !Number.isFinite(Date.parse(value))
  )
    return invalidStatus();
  return value;
}

function syncDetails(value: unknown, allowed: Reading[]): WatchSync {
  if (!value || typeof value !== "object" || Array.isArray(value)) return invalidStatus();
  function parse(name: Reading): ReadingSync {
    const item = (value as Record<string, unknown>)[name];
    if (!item || typeof item !== "object" || !("status" in item)) return invalidStatus();
    const status = syncStates.find((state) => state === item.status);
    if (!status || (!allowed.includes(name) && status !== "denied")) return invalidStatus();
    const reason = "stale_reason" in item ? item.stale_reason : undefined;
    if (reason !== undefined && (status !== "stale" || (reason !== "reading" && reason !== "sync")))
      return invalidStatus();
    if (status === "denied") return { status };
    const last_success_at = time("last_success_at" in item ? item.last_success_at : null);
    const latest_reading_at = time("latest_reading_at" in item ? item.latest_reading_at : null);
    // A measurement cannot arrive before it was taken. Freshness thresholds belong to the server.
    if (status === "ok" && (!last_success_at || !latest_reading_at)) return invalidStatus();
    if (
      latest_reading_at &&
      (!last_success_at || Date.parse(latest_reading_at) > Date.parse(last_success_at))
    )
      return invalidStatus();
    const result: ReadingSync = { status, last_success_at, latest_reading_at };
    if (result.status === "stale" && reason) result.stale_reason = reason;
    return result;
  }
  return { steps: parse("steps"), heart_rate: parse("heart_rate"), sleep: parse("sleep") };
}

export async function getWearableStatus(signal: AbortSignal): Promise<WearableStatus> {
  const payload = await apiGet<{
    status?: unknown;
    google_health?: unknown;
    granted?: unknown;
    sync?: unknown;
    setup_issues?: unknown;
  } | null>("/wearables/status", { signal });
  const { status, google_health, granted, sync, setup_issues } = payload ?? {};
  if (setup_issues !== undefined) {
    if (
      status !== "invalid_settings" ||
      google_health !== undefined ||
      granted !== undefined ||
      sync !== undefined ||
      !Array.isArray(setup_issues)
    )
      return invalidStatus();
    // Never forward arbitrary server diagnostics, URLs or configured values.
    const issues = setupIssues.filter((name) => setup_issues.includes(name));
    if (!issues.length || issues.length !== setup_issues.length) return invalidStatus();
    return { status, setup_issues: issues };
  }
  if (google_health === true && Array.isArray(granted)) {
    // Show only the known categories, never raw provider scopes or response fields.
    const allowed = readings.filter((name) => granted.includes(name));
    if (
      allowed.length === granted.length &&
      ((status === "connected" && allowed.length === readings.length) ||
        (status === "partial" && allowed.length > 0 && allowed.length < readings.length) ||
        (allowed.length === 0 &&
          (status === "disconnected" ||
            status === "migration_required" ||
            status === "denied" ||
            status === "reconnect_required")))
    ) {
      return {
        google_health,
        status,
        granted: allowed,
        ...(sync === undefined ? {} : { sync: syncDetails(sync, allowed) })
      };
    }
  }
  if (
    google_health === undefined &&
    granted === undefined &&
    sync === undefined &&
    (status === "disconnected" ||
      status === "migration_required" ||
      status === "invalid_settings" ||
      status === "demo" ||
      status === "connected")
  ) {
    return { status };
  }
  return invalidStatus();
}

export async function startGoogleHealth(signal: AbortSignal): Promise<string> {
  const payload = await apiPost<{ authorization_url?: unknown } | null>(
    "/google-health/oauth/start",
    undefined,
    { signal }
  );
  const url = payload?.authorization_url;
  // Allow just Google's authorization endpoint with a nonempty query and no fragment.
  if (
    typeof url !== "string" ||
    !/^https:\/\/accounts\.google\.com\/o\/oauth2\/v2\/auth\?[A-Za-z0-9._~%+&=:/?-]+$/.test(url)
  ) {
    throw createApiError({ message: "Invalid Google sign-in link." });
  }
  return url;
}

export async function unlinkGoogleHealth(signal: AbortSignal) {
  const payload = await apiPost<{ revocation?: unknown } | null>(
    "/google-health/oauth/unlink",
    undefined,
    { signal }
  );
  const result = payload?.revocation;
  if (result === "confirmed" || result === "unconfirmed" || result === "not_needed") {
    return result;
  }
  throw createApiError({ message: "Invalid Google disconnect response." });
}
