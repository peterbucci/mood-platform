import type {
  DeleteRequestResponse,
  FeatureRequestRecord,
  PendingRequestCountResponse,
  RequestListResponse,
  RequestStatus
} from "../types/requests";
import { apiDelete, apiGet } from "./client";
import { createApiError } from "./errors";

function parseRequestStatus(value: unknown): RequestStatus | null {
  if (value === "pending" || value === "fulfilled" || value === "canceled") {
    return value;
  }
  return null;
}

function pickString(value: unknown): string | null {
  return typeof value === "string" && value.trim().length > 0 ? value.trim() : null;
}

function toRequestMoodLabel(payload: unknown): FeatureRequestRecord["label"] {
  if (!payload || typeof payload !== "object") {
    return undefined;
  }

  const record = payload as Record<string, unknown>;
  const labelCandidate =
    (typeof record.label === "object" ? record.label : undefined) ??
    (typeof record.moodLabel === "object" ? record.moodLabel : undefined) ??
    (typeof record.mood_label === "object" ? record.mood_label : undefined);

  if (!labelCandidate || typeof labelCandidate !== "object") {
    return undefined;
  }

  const labelRecord = labelCandidate as Record<string, unknown>;
  const category = pickString(labelRecord.category);
  const emotion =
    pickString(labelRecord.emotion) ??
    pickString(labelRecord.emotionWord) ??
    pickString(labelRecord.emotion_word);

  if (!category && !emotion) {
    return undefined;
  }

  return {
    category,
    emotion
  };
}

function toRequestRecord(payload: unknown): FeatureRequestRecord | null {
  if (!payload || typeof payload !== "object") {
    return null;
  }
  const record = payload as Partial<FeatureRequestRecord>;
  const parsedStatus = parseRequestStatus(record.status);
  if (
    typeof record.id !== "string" ||
    typeof record.userId !== "string" ||
    typeof record.createdAt !== "number" ||
    parsedStatus === null ||
    typeof record.source !== "string"
  ) {
    return null;
  }
  return {
    id: record.id,
    userId: record.userId,
    createdAt: record.createdAt,
    status: parsedStatus,
    featureId: typeof record.featureId === "string" ? record.featureId : null,
    source: record.source,
    label: toRequestMoodLabel(payload)
  };
}

export async function getRequests(
  limit = 20,
  offset = 0,
  signal?: AbortSignal
): Promise<FeatureRequestRecord[]> {
  const query = new URLSearchParams({ limit: String(limit), offset: String(offset) });
  const queriedPayload = await apiGet<Partial<RequestListResponse>>(
    `/requests?${query.toString()}`,
    { signal }
  );

  if (!queriedPayload || !Array.isArray(queriedPayload.items)) {
    throw createApiError({ message: "Invalid request list payload." });
  }

  return queriedPayload.items
    .map((item) => toRequestRecord(item))
    .filter((item): item is FeatureRequestRecord => item !== null);
}

export async function getPendingRequestCount(signal?: AbortSignal): Promise<number> {
  const payload = await apiGet<Partial<PendingRequestCountResponse>>("/requests/pending/count", {
    signal
  });

  if (!payload || typeof payload.pendingCount !== "number") {
    throw createApiError({ message: "Invalid pending request count payload." });
  }

  return payload.pendingCount;
}

export async function deleteRequest(requestId: string): Promise<DeleteRequestResponse> {
  const payload = await apiDelete<Partial<DeleteRequestResponse>>(`/requests/${requestId}`);
  if (!payload || typeof payload.id !== "string") {
    throw createApiError({ message: "Invalid delete request payload." });
  }

  return { id: payload.id };
}
