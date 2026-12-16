import type { Answers, DiaryEntry, Submission } from "../types/diary";
import { snapshotReadings } from "../utils/wearableSignals";
import { apiDelete, apiGet, apiPatch, apiPost } from "./client";

function path(id: string) {
  return `/diary/${encodeURIComponent(id)}`;
}

export function getDiary(offset: number, limit: number, signal: AbortSignal) {
  return apiGet<DiaryEntry[]>(`/diary?limit=${limit}&offset=${offset}`, { signal });
}

export function getEntry(id: string, signal: AbortSignal) {
  return apiGet<DiaryEntry>(path(id), { signal });
}

type SnapshotResponse = {
  entry_id: string;
  cutoff: string;
  extractor_version: string | null;
  signals: unknown;
  status: "pending" | "missing" | "partial" | "available" | "unavailable";
  window_start: string | null;
  window_end: string | null;
};

export async function getEntrySnapshot(
  entry: Pick<DiaryEntry, "id" | "observed_at"> | "latest",
  signal: AbortSignal
) {
  const endpoint = entry === "latest" ? "/diary/snapshots/latest" : `${path(entry.id)}/snapshot`;
  const snapshot = await apiGet<SnapshotResponse | null>(endpoint, { signal });
  if (entry === "latest" && snapshot === null) return null;
  if (
    !snapshot ||
    typeof snapshot.entry_id !== "string" ||
    !Number.isFinite(Date.parse(snapshot.cutoff)) ||
    (entry !== "latest" &&
      (snapshot.entry_id !== entry.id ||
        Date.parse(snapshot.cutoff) !== Date.parse(entry.observed_at))) ||
    !["pending", "missing", "partial", "available", "unavailable"].includes(snapshot.status)
  ) {
    throw new Error("Unexpected check-in snapshot");
  }
  return {
    status: snapshot.status,
    configured: snapshot.extractor_version != null,
    cutoff: snapshot.cutoff,
    windowStart: snapshot.window_start,
    windowEnd: snapshot.window_end,
    readings:
      snapshot.status === "pending" || snapshot.status === "unavailable"
        ? []
        : snapshotReadings(snapshot)
  };
}

export function saveEntry(payload: Submission, signal: AbortSignal) {
  return apiPost<DiaryEntry>("/diary", payload, { signal });
}

export function correctEntry(entry: DiaryEntry, answers: Answers, signal: AbortSignal) {
  return apiPatch<DiaryEntry>(
    path(entry.id),
    { expected_revision: entry.revision, ...answers },
    { signal }
  );
}

export function deleteEntry(id: string, signal: AbortSignal) {
  return apiDelete<void>(path(id), { parseAs: "none", signal });
}

export function skipPrompt(id: string, signal: AbortSignal) {
  return apiPost<void>(`/diary/prompts/${encodeURIComponent(id)}/skip`, undefined, {
    parseAs: "none",
    signal
  });
}
