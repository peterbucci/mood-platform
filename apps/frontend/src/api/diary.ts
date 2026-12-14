import type { Answers, DiaryEntry, Submission } from "../types/diary";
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
