import type { PromptEvent } from "../reminders/model";
import { apiGet, apiPost } from "./client";

type Receipt = { server_time: string; conflicts: string[] };

export async function getSkippedReminders(signal: AbortSignal) {
  const report = await apiGet<{ rows: { status: string; skipped_at: string | null }[] }>(
    "/diary/prompts/report",
    { signal }
  );
  return report.rows
    .filter((row) => row.status === "skipped")
    .map((row) => row.skipped_at)
    .filter((time): time is string => !!time && Number.isFinite(Date.parse(time)));
}

export function syncPrompts(deviceId: string, events: PromptEvent[], signal: AbortSignal) {
  return apiPost<Receipt>(
    "/diary/prompts/sync",
    { device_id: deviceId, device_time: new Date().toISOString(), events },
    { signal }
  );
}
