import type { NativeStackScreenProps } from "@react-navigation/native-stack";
import { Pressable, StyleSheet, Text, View } from "react-native";

import { getWearableStatus } from "../api/wearables";
import EntryReadings from "../components/features/EntryReadings";
import WatchSyncDetails from "../components/features/WatchSyncDetails";
import AppButton from "../components/ui/AppButton";
import AppCard from "../components/ui/AppCard";
import Icon, { IconBadge } from "../components/ui/Icon";
import InfoText from "../components/ui/InfoText";
import { useDiaryResource } from "../hooks/useDiaryResource";
import type { RootStackParamList } from "../router/AppRouter";
import { colors, spacing, typography } from "../theme";
import { wearableCopy } from "../utils/wearableStatus";

type Props = NativeStackScreenProps<RootStackParamList, "Health">;

const history = [
  {
    route: "Features",
    title: "Past readings",
    summary: "Activity, heart rate, sleep and older mood labels",
    icon: "archive"
  },
  {
    route: "Requests",
    title: "Past requests",
    summary: "When the app asked Fitbit for data",
    icon: "clock"
  }
] as const;

export default function HealthPage({ navigation }: Props) {
  const { data, failed, needsAccess, retry } = useDiaryResource(getWearableStatus);
  const connection = data && wearableCopy(data);
  return (
    <>
      <AppCard style={styles.connection}>
        <View style={styles.row}>
          <IconBadge name="watch" tone="blue" />
          <View style={styles.label}>
            <Text style={styles.subtitle}>Watch connection</Text>
            <Text accessibilityLiveRegion="polite" style={styles.title}>
              {connection?.title ?? (failed ? "Unavailable" : "Checking connection…")}
            </Text>
          </View>
        </View>
        {connection ? (
          <>
            <InfoText>{connection.message}</InfoText>
            {data && <WatchSyncDetails connection={data} />}
            <AppButton
              label="Watch settings"
              variant="outline"
              onPress={() => navigation.navigate("Settings", { watch: true })}
            />
          </>
        ) : (
          failed && (
            <>
              <InfoText>
                {needsAccess
                  ? "Verify your key in Settings to see your watch connection."
                  : "We couldn’t check your watch connection. You can still check in."}
              </InfoText>
              <AppButton
                label={needsAccess ? "Open diary access" : "Try again"}
                variant="outline"
                onPress={
                  needsAccess ? () => navigation.navigate("Settings", { access: true }) : retry
                }
              />
            </>
          )
        )}
      </AppCard>
      <Text accessibilityRole="header" style={[styles.title, styles.history]}>
        Watch readings
      </Text>
      <EntryReadings latest />
      <Text accessibilityRole="header" style={[styles.title, styles.history]}>
        Fitbit history
      </Text>
      <AppCard style={styles.links}>
        {history.map(({ route, title, summary, icon }, index) => (
          <Pressable
            key={route}
            accessibilityRole="button"
            accessibilityLabel={title}
            accessibilityHint={summary}
            onPress={() => navigation.navigate(route)}
            style={({ pressed }) => [
              styles.row,
              styles.link,
              index > 0 && styles.divider,
              pressed && styles.pressed
            ]}
          >
            <IconBadge name={icon} tone={index === 0 ? "mint" : "purple"} />
            <View style={styles.label}>
              <Text style={styles.linkTitle}>{title}</Text>
              <Text style={styles.subtitle}>{summary}</Text>
            </View>
            <Icon name="chevron-right" size={18} color={colors.textMuted} />
          </Pressable>
        ))}
      </AppCard>
      <InfoText tone="helper">
        These records are read-only. Older mood labels stay separate from your ratings in Trends.
      </InfoText>
    </>
  );
}

const styles = StyleSheet.create({
  connection: { gap: spacing.md },
  row: { flexDirection: "row", alignItems: "center", gap: spacing.md },
  label: { flex: 1, gap: spacing.xxs },
  title: { ...typography.sectionTitle, color: colors.textPrimary },
  history: { marginTop: spacing.md },
  subtitle: { ...typography.helper, color: colors.textSecondary },
  linkTitle: { ...typography.cardTitle, color: colors.textPrimary },
  links: { paddingVertical: 0, gap: 0 },
  link: { paddingVertical: spacing.lg },
  divider: { borderTopWidth: StyleSheet.hairlineWidth, borderTopColor: colors.border },
  pressed: { opacity: 0.65 }
});
