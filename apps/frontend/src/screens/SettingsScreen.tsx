import { useCallback, useState } from "react";
import { StyleSheet, Text, View } from "react-native";

import { getWearableStatus, type WearableStatus } from "../api/wearables";
import MeasurementPilot from "../components/settings/MeasurementPilot";
import OwnerAccessCard from "../components/settings/OwnerAccessCard";
import ReminderSettings from "../components/settings/ReminderSettings";
import SettingsSectionHeader from "../components/settings/SettingsSectionHeader";
import LoadingState from "../components/states/LoadingState";
import AppButton from "../components/ui/AppButton";
import AppCard from "../components/ui/AppCard";
import InfoText from "../components/ui/InfoText";
import { useDiaryResource } from "../hooks/useDiaryResource";
import { colors, spacing, typography } from "../theme";

const wearableCopy: Record<WearableStatus, { title: string; message: string }> = {
  disconnected: {
    title: "Disconnected",
    message: "You can check in and read your diary without connecting a wearable."
  },
  migration_required: {
    title: "Migration required",
    message:
      "Fitbit sync has ended. Your history is safe and you can still check in. When Google Health sync is available, you’ll need to grant access again."
  },
  invalid_settings: {
    title: "Invalid settings",
    message:
      "Check the server startup logs for Google Health settings to fix. You can still check in and read your diary."
  },
  demo: {
    title: "Demo",
    message: "This demo uses sample data. It does not read from your wearable."
  },
  connected: {
    title: "Connected",
    message: "You can save a check-in even when your wearable hasn’t synced yet."
  }
};

export default function SettingsScreen({ onForget }: { onForget?: () => void }) {
  const [version, setVersion] = useState<number | null>(null);
  const onAccessChange = useCallback((available: boolean) => {
    // Replacing or forgetting an owner key discards the previous connection state.
    setVersion((previous) => (available ? (previous ?? 0) + 1 : null));
  }, []);

  return (
    <View style={styles.container}>
      <Text accessibilityRole="header" style={styles.pageTitle}>
        Settings
      </Text>
      <OwnerAccessCard onAccessChange={onAccessChange} onForget={onForget} />
      {version !== null && (
        <>
          <ReminderSettings key={`reminders-${version}`} />
          <MeasurementPilot key={`pilot-${version}`} />
          <WearableSettings key={version} />
        </>
      )}
    </View>
  );
}

function WearableSettings() {
  const { data, failed, needsAccess, retry } = useDiaryResource(getWearableStatus);

  if (!failed && !data) {
    return <LoadingState message="Checking wearable connection..." />;
  }

  return (
    <AppCard>
      <SettingsSectionHeader title="Wearable sync" />
      {data ? (
        <>
          <Text accessibilityLiveRegion="polite" style={styles.status}>
            {wearableCopy[data].title}
          </Text>
          <InfoText tone="helper">{wearableCopy[data].message}</InfoText>
        </>
      ) : (
        <Text accessibilityRole="alert" style={styles.error}>
          {needsAccess
            ? "Verify your owner key above to check wearable sync."
            : "Could not check wearable sync. Your diary works without a wearable."}
        </Text>
      )}
      <AppButton
        label={failed ? "Try again" : "Refresh status"}
        onPress={retry}
        style={styles.inlineButton}
        variant="outline"
      />
    </AppCard>
  );
}

const styles = StyleSheet.create({
  container: {
    gap: spacing.md
  },
  inlineButton: {
    alignSelf: "flex-start"
  },
  pageTitle: {
    ...typography.title,
    color: colors.textPrimary
  },
  status: {
    ...typography.bodyStrong,
    color: colors.textPrimary
  },
  error: {
    ...typography.body,
    color: colors.dangerText
  }
});
