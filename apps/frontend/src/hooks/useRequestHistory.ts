import { useCallback, useEffect, useRef, useState } from "react";

import { getFeatures } from "../api/features";
import { deleteRequest, getPendingRequestCount, getRequests } from "../api/requests";
import type { FeatureRequestRecord } from "../types/requests";

type RefreshMode = "initial" | "manual";

type UseRequestHistoryOptions = {
  enabled?: boolean;
  limit?: number;
  offset?: number;
};

type UseRequestHistoryResult = {
  deleteErrorById: Record<string, string>;
  deleteRequestRecord: (requestId: string) => Promise<void>;
  deletingById: Record<string, boolean>;
  requests: FeatureRequestRecord[];
  pendingCount: number;
  errorMessage: string | null;
  isInitialLoading: boolean;
  isRefreshing: boolean;
  refresh: () => Promise<void>;
};

const DEFAULT_DELETE_ERROR_MESSAGE = "Unable to delete request. Please try again.";

function dedupeRequestsById(requests: FeatureRequestRecord[]): FeatureRequestRecord[] {
  const byId = new Map<string, FeatureRequestRecord>();
  for (const request of requests) {
    byId.set(request.id, request);
  }

  return Array.from(byId.values()).sort((a, b) => b.createdAt - a.createdAt);
}

function mergeRequestLabelsFromFeatures(
  requests: FeatureRequestRecord[],
  features: Array<{ id: string; label?: FeatureRequestRecord["label"] }>
): FeatureRequestRecord[] {
  const labelByFeatureId = new Map<string, FeatureRequestRecord["label"]>();
  for (const feature of features) {
    if (feature.label) {
      labelByFeatureId.set(feature.id, feature.label);
    }
  }

  return requests.map((request) => {
    if (request.label || !request.featureId) {
      return request;
    }

    const label = labelByFeatureId.get(request.featureId);
    if (!label) {
      return request;
    }

    return {
      ...request,
      label
    };
  });
}

export function useRequestHistory({
  enabled = true,
  limit = 20,
  offset = 0
}: UseRequestHistoryOptions = {}): UseRequestHistoryResult {
  const [deleteErrorById, setDeleteErrorById] = useState<Record<string, string>>({});
  const [deletingById, setDeletingById] = useState<Record<string, boolean>>({});
  const [requests, setRequests] = useState<FeatureRequestRecord[]>([]);
  const [pendingCount, setPendingCount] = useState(0);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [isInitialLoading, setIsInitialLoading] = useState(false);
  const [isRefreshing, setIsRefreshing] = useState(false);

  const inFlightRef = useRef<AbortController | null>(null);
  const focusedRef = useRef(false);
  const deletingByIdRef = useRef<Record<string, boolean>>({});

  const loadSnapshot = useCallback(
    async (mode: RefreshMode) => {
      if (!focusedRef.current || inFlightRef.current) {
        return;
      }

      const controller = new AbortController();
      inFlightRef.current = controller;
      const { signal } = controller;
      if (mode === "initial") {
        setIsInitialLoading(true);
      }
      if (mode === "manual") {
        setIsRefreshing(true);
      }

      try {
        const [nextRequests, nextPendingCount] = await Promise.all([
          getRequests(limit, offset, signal),
          getPendingRequestCount(signal)
        ]);
        if (signal.aborted) return;
        const nextFeatures = nextRequests.some((request) => request.featureId && !request.label)
          ? await getFeatures(Math.max(limit, 100), 0, signal).catch(() => [])
          : [];
        if (signal.aborted) return;
        const requestsWithLabels = mergeRequestLabelsFromFeatures(nextRequests, nextFeatures);
        setRequests(dedupeRequestsById(requestsWithLabels));
        setPendingCount(nextPendingCount);
        setErrorMessage(null);
      } catch (error) {
        if (signal.aborted) return;
        const message = error instanceof Error ? error.message : "Failed to load requests.";
        setErrorMessage(message);
      } finally {
        if (inFlightRef.current === controller) {
          inFlightRef.current = null;
          setIsInitialLoading(false);
          setIsRefreshing(false);
        }
      }
    },
    [limit, offset]
  );

  // Archived requests can remain pending indefinitely. Only refresh on focus or explicit action.
  useEffect(() => {
    if (!enabled) return;
    focusedRef.current = true;
    setIsRefreshing(false);
    void loadSnapshot("initial");
    return () => {
      focusedRef.current = false;
      inFlightRef.current?.abort();
      inFlightRef.current = null;
    };
  }, [enabled, loadSnapshot]);

  const refresh = useCallback(async () => {
    await loadSnapshot("manual");
  }, [loadSnapshot]);

  const deleteRequestRecord = useCallback(
    async (requestId: string) => {
      if (deletingByIdRef.current[requestId]) {
        return;
      }

      deletingByIdRef.current[requestId] = true;
      setDeletingById((current) => ({
        ...current,
        [requestId]: true
      }));

      setDeleteErrorById((current) => {
        if (!current[requestId]) {
          return current;
        }
        const next = { ...current };
        delete next[requestId];
        return next;
      });

      const deletedRequest = requests.find((request) => request.id === requestId) ?? null;

      try {
        await deleteRequest(requestId);
        setRequests((current) => current.filter((request) => request.id !== requestId));
        if (deletedRequest?.status === "pending") {
          setPendingCount((current) => Math.max(0, current - 1));
        }
        await loadSnapshot("manual");
      } catch {
        const message = DEFAULT_DELETE_ERROR_MESSAGE;
        setDeleteErrorById((current) => ({
          ...current,
          [requestId]: message
        }));
        throw new Error(message);
      } finally {
        delete deletingByIdRef.current[requestId];
        setDeletingById((current) => {
          const next = { ...current };
          delete next[requestId];
          return next;
        });
      }
    },
    [loadSnapshot, requests]
  );

  return {
    deleteErrorById,
    deleteRequestRecord,
    deletingById,
    requests,
    pendingCount,
    errorMessage,
    isInitialLoading,
    isRefreshing,
    refresh
  };
}
