import { apiGet } from "./client";
import { createApiError } from "./errors";

export type WearableStatus = "disconnected" | "migration_required" | "demo" | "connected";

export async function getWearableStatus(signal: AbortSignal): Promise<WearableStatus> {
  const payload = await apiGet<{ status?: unknown } | null>("/wearables/status", { signal });
  const status = payload?.status;
  if (
    status === "disconnected" ||
    status === "migration_required" ||
    status === "demo" ||
    status === "connected"
  ) {
    return status;
  }
  throw createApiError({ message: "Invalid wearable status." });
}
