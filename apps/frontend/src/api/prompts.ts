import type { PromptEvent } from "../reminders/model";
import { apiPost } from "./client";

type Receipt = { server_time: string; conflicts: string[] };

export function syncPrompts(deviceId: string, events: PromptEvent[], signal: AbortSignal) {
  return apiPost<Receipt>(
    "/diary/prompts/sync",
    { device_id: deviceId, device_time: new Date().toISOString(), events },
    { signal }
  );
}
