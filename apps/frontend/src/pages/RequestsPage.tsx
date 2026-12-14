import { useCallback, useMemo, useState } from "react";
import { useIsFocused, useNavigation } from "@react-navigation/native";
import type { NativeStackNavigationProp } from "@react-navigation/native-stack";
import { ActivityIndicator, Pressable, StyleSheet, Text, View } from "react-native";

import DeleteRequestConfirmationModal from "../components/requests/DeleteRequestConfirmationModal";
import EmptyRequestsState from "../components/requests/EmptyRequestsState";
import RequestList from "../components/requests/RequestList";
import RequestSummaryCard from "../components/requests/RequestSummaryCard";
import AppButton from "../components/ui/AppButton";
import AppCard from "../components/ui/AppCard";
import InfoText from "../components/ui/InfoText";
import { useRequestHistory } from "../hooks/useRequestHistory";
import type { RootStackParamList } from "../router/AppRouter";
import { colors, radius, spacing, typography } from "../theme";
import type { FeatureRequestRecord } from "../types/requests";
import { getMoodDisplayModel } from "../utils/moodFormatting";
import { formatRequestRelativeTime, isSameLocalDay } from "../utils/requestFormatting";

export default function RequestsPage() {
  const navigation = useNavigation<NativeStackNavigationProp<RootStackParamList>>();
  const isFocused = useIsFocused();
  const [deleteModalError, setDeleteModalError] = useState<string | null>(null);
  const [requestPendingDelete, setRequestPendingDelete] = useState<FeatureRequestRecord | null>(
    null
  );
  const [successMessage, setSuccessMessage] = useState<string | null>(null);
  const {
    deleteErrorById,
    deleteRequestRecord,
    deletingById,
    requests,
    pendingCount,
    errorMessage,
    isInitialLoading,
    isRefreshing,
    refresh
  } = useRequestHistory({ enabled: isFocused });

  const handleOpenFeature = useCallback(
    (featureId: string) => {
      navigation.navigate("FeatureDetail", { id: featureId });
    },
    [navigation]
  );

  const handleDeleteModalClose = useCallback(() => {
    setDeleteModalError(null);
    setRequestPendingDelete(null);
  }, []);

  const handleConfirmDelete = useCallback(async () => {
    if (!requestPendingDelete) {
      return;
    }

    try {
      await deleteRequestRecord(requestPendingDelete.id);
      setDeleteModalError(null);
      setRequestPendingDelete(null);
      setSuccessMessage("Request deleted successfully.");
    } catch (error) {
      setDeleteModalError(
        error instanceof Error ? error.message : "Unable to delete request. Please try again."
      );
    }
  }, [deleteRequestRecord, requestPendingDelete]);

  const handleDeleteRequestPress = useCallback(
    (requestId: string) => {
      const targetRequest = requests.find((request) => request.id === requestId) ?? null;
      setDeleteModalError(null);
      setRequestPendingDelete(targetRequest);
      setSuccessMessage(null);
    },
    [requests]
  );

  const nowMs = Date.now();
  const completedTodayCount = useMemo(
    () =>
      requests.filter(
        (request) => request.status === "fulfilled" && isSameLocalDay(request.createdAt, nowMs)
      ).length,
    [nowMs, requests]
  );
  const latestFulfilledRequest = useMemo(
    () => requests.find((request) => request.status === "fulfilled") ?? null,
    [requests]
  );
  const latestCaptureMood = latestFulfilledRequest
    ? getMoodDisplayModel(latestFulfilledRequest.label).text
    : "No completed captures yet";

  const pendingValue = isInitialLoading ? "--" : String(pendingCount);
  const completedTodayValue = isInitialLoading ? "--" : String(completedTodayCount);
  const lastCaptureValue = isInitialLoading
    ? "Loading"
    : latestFulfilledRequest
      ? formatRequestRelativeTime(latestFulfilledRequest.createdAt, nowMs)
      : "No captures";
  return (
    <View style={styles.container}>
      <View style={styles.pageHeader}>
        <View style={styles.pageHeaderCopy}>
          <Text style={styles.pageTitle}>Requests</Text>
          <Text style={styles.pageSubtitle}>
            Fitbit requests have ended. You can review past requests here and find new check-ins in
            Diary.
          </Text>
        </View>
        <Pressable
          accessibilityRole="button"
          disabled={isRefreshing || isInitialLoading}
          onPress={() => void refresh()}
          style={[
            styles.refreshButton,
            isRefreshing || isInitialLoading ? styles.refreshButtonDisabled : null
          ]}
          testID="requests-refresh-button"
        >
          <Text style={styles.refreshButtonText}>{isRefreshing ? "Refreshing..." : "Refresh"}</Text>
        </Pressable>
      </View>

      <View style={styles.summaryGrid}>
        <View style={styles.summaryHalf}>
          <RequestSummaryCard
            detail={pendingCount > 0 ? "Archived without a snapshot" : "No unfinished requests"}
            label="Incomplete"
            tone={pendingCount > 0 ? "warning" : "neutral"}
            value={pendingValue}
          />
        </View>
        <View style={styles.summaryHalf}>
          <RequestSummaryCard
            detail={completedTodayCount > 0 ? "Ready to review" : "Nothing completed today"}
            label="Completed today"
            tone={completedTodayCount > 0 ? "success" : "neutral"}
            value={completedTodayValue}
          />
        </View>
        <View style={styles.summaryFull}>
          <RequestSummaryCard
            detail={latestCaptureMood}
            label="Last capture"
            tone={latestFulfilledRequest ? "info" : "neutral"}
            value={lastCaptureValue}
          />
        </View>
      </View>

      {successMessage ? (
        <View style={styles.successBanner}>
          <Text style={styles.successBannerTitle}>Request deleted</Text>
          <InfoText tone="success">{successMessage}</InfoText>
        </View>
      ) : null}

      <AppCard style={styles.historyCard}>
        <Text style={styles.sectionTitle}>Request history</Text>

        {isInitialLoading ? (
          <View style={styles.inlineState}>
            <ActivityIndicator color={colors.primary} size="small" />
            <InfoText tone="helper">Loading recent captures...</InfoText>
          </View>
        ) : null}

        {!isInitialLoading && errorMessage && requests.length === 0 ? (
          <View style={styles.inlineState}>
            <Text style={styles.errorTitle}>Unable to load recent captures</Text>
            <InfoText tone="danger">{errorMessage}</InfoText>
            <AppButton
              label="Try Again"
              onPress={() => void refresh()}
              style={styles.inlineButton}
              variant="neutral"
            />
          </View>
        ) : null}

        {!isInitialLoading && !errorMessage && requests.length === 0 ? (
          <EmptyRequestsState />
        ) : null}

        {!isInitialLoading && requests.length > 0 ? (
          <>
            {errorMessage ? (
              <InfoText tone="warning">
                Showing your latest activity. Refresh to check for new updates.
              </InfoText>
            ) : null}
            <RequestList
              deleteErrorById={deleteErrorById}
              deletingById={deletingById}
              onPressDelete={handleDeleteRequestPress}
              onPressFeature={handleOpenFeature}
              requests={requests}
            />
          </>
        ) : null}
      </AppCard>

      <DeleteRequestConfirmationModal
        errorMessage={deleteModalError}
        isDeleting={Boolean(requestPendingDelete && deletingById[requestPendingDelete.id])}
        onCancel={handleDeleteModalClose}
        onConfirm={() => void handleConfirmDelete()}
        request={requestPendingDelete}
        visible={requestPendingDelete !== null}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    gap: spacing.lg
  },
  errorTitle: {
    ...typography.bodyStrong,
    color: colors.textPrimary
  },
  historyCard: {
    gap: spacing.md
  },
  inlineButton: {
    alignSelf: "flex-start",
    minWidth: 128
  },
  inlineState: {
    gap: spacing.xs,
    minHeight: 96,
    justifyContent: "center"
  },
  pageHeader: {
    alignItems: "flex-start",
    flexDirection: "row",
    gap: spacing.md,
    justifyContent: "space-between"
  },
  pageHeaderCopy: {
    flex: 1,
    gap: spacing.xxs
  },
  pageSubtitle: {
    ...typography.body,
    color: colors.textSecondary
  },
  pageTitle: {
    ...typography.title,
    color: colors.textPrimary
  },
  refreshButton: {
    backgroundColor: colors.surface,
    borderColor: colors.border,
    borderRadius: radius.pill,
    borderWidth: 1,
    minHeight: 34,
    justifyContent: "center",
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.xs
  },
  refreshButtonDisabled: {
    opacity: 0.6
  },
  refreshButtonText: {
    ...typography.helper,
    color: colors.textPrimary,
    fontWeight: "700"
  },
  sectionTitle: {
    ...typography.cardTitle,
    color: colors.textPrimary
  },
  successBanner: {
    backgroundColor: colors.successSurface,
    borderColor: colors.successBorder,
    borderRadius: radius.sm,
    borderWidth: 1,
    gap: spacing.xxs,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm
  },
  successBannerTitle: {
    ...typography.bodyStrong,
    color: colors.successText
  },
  summaryGrid: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: spacing.md,
    justifyContent: "space-between"
  },
  summaryFull: {
    width: "100%"
  },
  summaryHalf: {
    width: "48%"
  }
});
