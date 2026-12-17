import { useCallback } from "react";
import { StyleSheet, View } from "react-native";

import { getEntrySnapshot } from "../../api/diary";
import { useDiaryResource } from "../../hooks/useDiaryResource";
import { spacing } from "../../theme";
import type { DiaryEntry } from "../../types/diary";
import { formatTimestamp } from "../../utils/featureFormatting";
import AppButton from "../ui/AppButton";
import AppCard from "../ui/AppCard";
import { IconBadge } from "../ui/Icon";
import InfoText from "../ui/InfoText";
import FeatureSectionCard from "./FeatureSectionCard";
import FeatureValueRow from "./FeatureValueRow";
import ReadingGroups from "./ReadingGroups";

type Target = { entry: DiaryEntry; latest?: never } | { latest: true; entry?: never };

function SavedReadings({ entry, latest }: Target) {
  const read = useCallback(
    (signal: AbortSignal) => getEntrySnapshot(latest ? "latest" : entry, signal),
    [entry, latest]
  );
  const { data, failed, needsAccess, retry } = useDiaryResource(read);
  if (needsAccess)
    return <InfoText>Verify your owner key in Settings to see watch readings.</InfoText>;
  if (failed)
    return (
      <View style={styles.message}>
        <InfoText>We couldn’t load these readings. Check your connection and try again.</InfoText>
        <AppButton label="Retry readings" onPress={retry} variant="outline" />
      </View>
    );
  if (data === undefined) return <InfoText tone="muted">Loading watch readings…</InfoText>;
  if (data === null) return <InfoText tone="muted">No saved check-ins yet.</InfoText>;

  return (
    <View style={styles.message}>
      {latest && <InfoText>{formatTimestamp(data.cutoff)}</InfoText>}
      {data.status === "pending" ? (
        <InfoText tone="muted">
          {data.configured
            ? "Watch readings are still pending for this check-in."
            : "Watch readings weren’t set up for this check-in."}
        </InfoText>
      ) : data.status === "unavailable" ? (
        <InfoText tone="muted">Watch readings aren’t available for this check-in.</InfoText>
      ) : (
        <>
          {data.status === "missing" && (
            <InfoText tone="muted">No watch readings were recorded for this check-in.</InfoText>
          )}
          {data.status === "partial" && (
            <InfoText tone="muted">
              Some readings are missing or cover only part of the time.
            </InfoText>
          )}
          <ReadingGroups
            readings={data.readings}
            details={
              <>
                <InfoText tone="helper">
                  Times are shown in your local time. Activity and heart rate cover the period
                  below. Sleep is the last main sleep before check-in.
                </InfoText>
                <FeatureValueRow label="Start time" value={formatTimestamp(data.windowStart)} />
                <FeatureValueRow label="End time" value={formatTimestamp(data.windowEnd)} />
              </>
            }
          />
        </>
      )}
    </View>
  );
}

export default function EntryReadings(props: Target) {
  return (
    <AppCard style={styles.card}>
      <FeatureSectionCard
        title={props.latest ? "Latest check-in" : "Watch readings"}
        leading={<IconBadge name={props.latest ? "health" : "watch"} />}
      >
        <SavedReadings {...props} />
      </FeatureSectionCard>
    </AppCard>
  );
}

const styles = StyleSheet.create({
  card: { paddingVertical: 0, gap: 0 },
  message: { gap: spacing.sm }
});
