import { StyleSheet, Text, View } from "react-native";

import { getSkippedReminders } from "../api/prompts";
import EntryReadings from "../components/features/EntryReadings";
import AppButton from "../components/ui/AppButton";
import AppCard from "../components/ui/AppCard";
import { IconBadge } from "../components/ui/Icon";
import InfoText from "../components/ui/InfoText";
import { useDiaryResource } from "../hooks/useDiaryResource";
import { colors, radius, spacing, typography } from "../theme";
import { formatTimestamp } from "../utils/featureFormatting";

export function DemoBanner() {
  return (
    <View style={styles.banner}>
      <Text style={styles.badge}>Demo</Text>
      <Text style={styles.note}>Use fictional entries only</Text>
    </View>
  );
}

export function DemoHealth() {
  return (
    <>
      <AppCard>
        <IconBadge name="watch" tone="blue" />
        <Text style={styles.title}>Simulated watch readings</Text>
        <InfoText>
          No device is connected. Save a check-in, then open Watch readings in that entry to see
          sample data arrive. Readings received later stay separate from the original measurements.
        </InfoText>
      </AppCard>
      <EntryReadings latest />
    </>
  );
}

export function DemoSettings() {
  const { data, failed, retry } = useDiaryResource(getSkippedReminders);
  return (
    <>
      <AppCard>
        <IconBadge name="book" />
        <Text style={styles.title}>About this demo</Text>
        <InfoText>
          This local diary uses synthetic data. Account setup, reminders and watch connections are
          disabled. Edits and deletions affect only the demo.
        </InfoText>
      </AppCard>
      <AppCard>
        <Text style={styles.title}>Try comparing two ratings</Text>
        <InfoText>
          Someone can feel on edge and exhausted at once. In Trends, switch between Activation and
          Energy to see examples of how they differ. Select a dot to inspect the original answer.
        </InfoText>
      </AppCard>
      <AppCard>
        <Text style={styles.title}>Skipped reminders</Text>
        <InfoText>
          Skipping a reminder leaves a gap in the diary. A partial check-in still appears with the
          questions you answered.
        </InfoText>
        {failed ? (
          <AppButton variant="outline" label="Retry reminders" onPress={retry} />
        ) : data ? (
          data.map((time) => (
            <InfoText key={time} tone="muted">
              Skipped · {formatTimestamp(time)}
            </InfoText>
          ))
        ) : (
          <InfoText tone="muted">Loading reminders.</InfoText>
        )}
      </AppCard>
    </>
  );
}

const styles = StyleSheet.create({
  banner: {
    backgroundColor: colors.primarySurface,
    flexDirection: "row",
    justifyContent: "center",
    alignItems: "center",
    gap: spacing.sm,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.xs
  },
  badge: {
    ...typography.badge,
    color: colors.inverseText,
    backgroundColor: colors.primaryStrong,
    borderRadius: radius.sm,
    paddingHorizontal: spacing.sm,
    paddingVertical: spacing.xxs
  },
  note: { ...typography.helper, color: colors.primaryStrong, flexShrink: 1 },
  title: { ...typography.sectionTitle, color: colors.textPrimary }
});
