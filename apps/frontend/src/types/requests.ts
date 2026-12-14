import type { MoodLabelValue } from "./mood";

export type RequestStatus = "pending" | "fulfilled" | "canceled";

export type FeatureRequestRecord = {
  id: string;
  userId: string;
  createdAt: number;
  status: RequestStatus;
  featureId: string | null;
  source: string;
  label?: MoodLabelValue;
};

export type DeleteRequestResponse = {
  id: string;
};

export type RequestListResponse = {
  items: FeatureRequestRecord[];
  limit: number;
  offset: number;
};

export type PendingRequestCountResponse = {
  pendingCount: number;
};
