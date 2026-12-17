import { useCallback } from "react";
import { StyleSheet, View } from "react-native";

import { getEntrySnapshot } from "../../api/diary";
import { DIARY_DEMO } from "../../config/env";
import { useDiaryResource } from "../../hooks/useDiaryResource";
import { spacing } from "../../theme";
import type { DiaryEntry } from "../../types/diary";
import { formatTimestamp, windowLengthMinutes } from "../../utils/featureFormatting";
import AppButton from "../ui/AppButton";
import AppCard from "../ui/AppCard";
import { IconBadge } from "../ui/Icon";
import InfoText from "../ui/InfoText";
import FeatureSectionCard from "./FeatureSectionCard";
import FeatureValueRow from "./FeatureValueRow";
import ReadingGroups from "./ReadingGroups";

type Target = { entry: DiaryEntry; latest?: never } | { latest: true; entry?: never };

// The app refreshes stored diary results. Only the backend worker contacts Google.
const refreshReadings = {
  intervalMs: DIARY_DEMO ? 2_000 : 30_000,
  while: (data: Awaited<ReturnType<typeof getEntrySnapshot>>) =>
    (DIARY_DEMO && data?.status === "pending" && data.configured) ||
    !!data?.readings.some(
      ({ watch }) => watch?.state === "waiting" || watch?.state === "temporary_error"
    )
};

function SavedReadings({ entry, latest }: Target) {
  const read = useCallback(
    (signal: AbortSignal) => getEntrySnapshot(latest ? "latest" : entry, signal),
    [entry, latest]
  );
  const { data, failed, needsAccess, retry } = useDiaryResource(read, refreshReadings);
  if (needsAccess)
    return <InfoText>Verify your owner key in Settings to see watch readings.</InfoText>;
  if (failed && !data)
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
      {failed && (
        <>
          <InfoText>Showing the last readings. We couldn't refresh them.</InfoText>
          <AppButton label="Retry readings" onPress={retry} variant="outline" />
        </>
      )}
      {latest && <InfoText>{formatTimestamp(data.cutoff)}</InfoText>}
      {DIARY_DEMO && data.status === "pending" && data.configured && (
        <InfoText tone="helper">Sample readings will appear here automatically.</InfoText>
      )}
      {data.status === "pending" && !data.readings.length ? (
        <InfoText tone="muted">
          {data.configured
            ? "Watch readings are still pending for this check-in."
            : "Watch readings weren’t set up for this check-in."}
        </InfoText>
      ) : data.status === "unavailable" ? (
        <InfoText tone="muted">Watch readings aren’t available for this check-in.</InfoText>
      ) : (
        <>
          {data.status === "missing" && !data.readings.some(({ watch }) => watch) && (
            <InfoText tone="muted">No watch readings were available at check-in.</InfoText>
          )}
          <ReadingGroups
            readings={data.readings}
            windowMinutes={windowLengthMinutes(data.windowStart, data.windowEnd)}
            details={
              <>
                <InfoText tone="helper">
                  Times are local. Steps and average heart rate use only the minutes with readings.
                  Sleep comes from the last main sleep before check-in.
                </InfoText>
                {data.windowStart && data.windowEnd && (
                  <>
                    <FeatureValueRow label="Start time" value={formatTimestamp(data.windowStart)} />
                    <FeatureValueRow label="End time" value={formatTimestamp(data.windowEnd)} />
                  </>
                )}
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
