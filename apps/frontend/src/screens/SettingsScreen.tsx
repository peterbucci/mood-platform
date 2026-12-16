import { useCallback, useState } from "react";
import { StyleSheet, View } from "react-native";

import { getWearableStatus } from "../api/wearables";
import MeasurementPilot from "../components/settings/MeasurementPilot";
import OwnerAccessCard from "../components/settings/OwnerAccessCard";
import ReminderSettings from "../components/settings/ReminderSettings";
import SettingsSection from "../components/settings/SettingsSection";
import StartScreenSetting from "../components/settings/StartScreenSetting";
import AppButton from "../components/ui/AppButton";
import InfoText from "../components/ui/InfoText";
import { useDiaryResource } from "../hooks/useDiaryResource";
import { colors, radius, spacing } from "../theme";
import { wearableCopy } from "../utils/wearableStatus";

type Props = { onForget?: () => void; startWithAccess?: boolean; startWithWatch?: boolean };

export default function SettingsScreen({ onForget, startWithAccess, startWithWatch }: Props) {
  const [version, setVersion] = useState<number | null>(null);
  const onAccessChange = useCallback((available: boolean) => {
    // Replacing or forgetting an owner key discards the previous connection state.
    setVersion((previous) => (available ? (previous ?? 0) + 1 : null));
  }, []);

  const deviceSettings = version !== null && (
    <View style={styles.group} key={version}>
      <ReminderSettings />
      <View style={styles.divider} />
      <WearableSettings initiallyOpen={startWithWatch} />
      <View style={styles.divider} />
      <StartScreenSetting />
    </View>
  );

  return (
    <View style={styles.container}>
      {!startWithAccess && deviceSettings}
      <View style={styles.group}>
        <OwnerAccessCard
          onAccessChange={onAccessChange}
          onForget={onForget}
          startWithAccess={startWithAccess}
        />
        {version !== null && (
          <>
            <View style={styles.divider} />
            <MeasurementPilot key={version} />
          </>
        )}
      </View>
      {startWithAccess && deviceSettings}
    </View>
  );
}

function WearableSettings({ initiallyOpen }: { initiallyOpen?: boolean }) {
  const { data, failed, needsAccess, retry } = useDiaryResource(getWearableStatus);
  const unavailable = needsAccess
    ? "Verify your owner key in Diary access."
    : "Could not check wearable sync.";

  return (
    <SettingsSection
      name="watch"
      tone="blue"
      title="Watch connection"
      initiallyOpen={initiallyOpen}
      summary={
        data ? wearableCopy[data].title : failed ? unavailable : "Checking wearable connection..."
      }
      disabled={!data && !failed}
      warning={failed || data === "invalid_settings"}
    >
      <InfoText>
        {data ? wearableCopy[data].message : "Your diary works without a wearable."}
      </InfoText>
      <AppButton
        label={failed ? "Try again" : "Refresh status"}
        onPress={retry}
        disabled={!data && !failed}
        variant="outline"
      />
    </SettingsSection>
  );
}

const styles = StyleSheet.create({
  container: { gap: spacing.lg },
  group: {
    backgroundColor: colors.surface,
    borderRadius: radius.lg,
    paddingHorizontal: spacing.lg
  },
  divider: { height: StyleSheet.hairlineWidth, backgroundColor: colors.border }
});
