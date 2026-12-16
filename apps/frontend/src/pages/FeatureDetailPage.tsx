import type { NativeStackScreenProps } from "@react-navigation/native-stack";
import { useCallback } from "react";
import { StyleSheet, Text, View } from "react-native";

import { isApiError } from "../api/errors";
import { getFeatureById } from "../api/features";
import ArchivedMood from "../components/features/ArchivedMood";
import FeatureValueRow from "../components/features/FeatureValueRow";
import ReadingGroups from "../components/features/ReadingGroups";
import EmptyState from "../components/states/EmptyState";
import ErrorState from "../components/states/ErrorState";
import LoadingState from "../components/states/LoadingState";
import AppButton from "../components/ui/AppButton";
import AppCard from "../components/ui/AppCard";
import InfoText from "../components/ui/InfoText";
import { useDiaryResource } from "../hooks/useDiaryResource";
import type { RootStackParamList } from "../router/AppRouter";
import { colors, spacing, typography } from "../theme";
import type { FeatureRecord } from "../types/features";
import { extractFeatureMetadata } from "../utils/featureFormatting";
import { legacyReadings } from "../utils/wearableSignals";

type Props = NativeStackScreenProps<RootStackParamList, "FeatureDetail">;

function Reading({ feature }: { feature: FeatureRecord }) {
  const metadata = extractFeatureMetadata(feature);
  const hasLabel = Boolean(feature.label?.category || feature.label?.emotion);
  return (
    <View style={styles.container}>
      <AppCard>
        <Text accessibilityRole="header" style={styles.title}>
          {metadata.createdAt}
        </Text>
        <InfoText tone="muted">Saved from {metadata.source}</InfoText>
        {hasLabel ? (
          <>
            <ArchivedMood label={feature.label} />
            <InfoText tone="helper">This mood label was saved without a score.</InfoText>
          </>
        ) : (
          <InfoText tone="helper">No mood label was saved.</InfoText>
        )}
      </AppCard>

      <AppCard style={styles.details}>
        <Text accessibilityRole="header" style={styles.heading}>
          Watch readings
        </Text>
        <ReadingGroups
          readings={legacyReadings(feature.data)}
          details={
            <>
              <FeatureValueRow label="Source" value={metadata.source} />
              <FeatureValueRow label="Start time (local)" value={metadata.windowStart} />
              <FeatureValueRow label="End time (local)" value={metadata.windowEnd} />
              <FeatureValueRow label="Original time zone" value={metadata.sourceTimezone} />
              <FeatureValueRow label="Extractor version" value={metadata.extractorVersion} />
            </>
          }
        />
      </AppCard>
    </View>
  );
}

export default function FeatureDetailPage({ route }: Props) {
  const { id } = route.params;
  const read = useCallback(
    async (signal: AbortSignal) => {
      try {
        return await getFeatureById(id, signal);
      } catch (error) {
        if (isApiError(error) && error.status === 404) return null;
        throw error;
      }
    },
    [id]
  );
  const { data, failed, needsAccess, retry } = useDiaryResource(read);

  if (failed) {
    return (
      <View style={styles.container}>
        <ErrorState
          message={
            needsAccess
              ? "Check your owner key in Settings to see this reading."
              : "We couldn't load this reading. Check your connection and try again."
          }
        />
        <AppButton label="Try again" onPress={retry} variant="outline" />
      </View>
    );
  }
  if (data === null) return <EmptyState message="This reading is no longer available." />;
  if (!data) return <LoadingState message="Loading reading…" />;
  return <Reading key={data.id} feature={data} />;
}

const styles = StyleSheet.create({
  container: { gap: spacing.md },
  title: { ...typography.cardTitle, color: colors.textPrimary },
  details: { gap: 0, paddingBottom: spacing.xs },
  heading: { ...typography.cardTitle, color: colors.textPrimary, marginBottom: spacing.md }
});
