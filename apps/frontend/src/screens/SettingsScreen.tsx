import { useCallback, useState } from "react";
import { StyleSheet, View } from "react-native";

import MeasurementPilot from "../components/settings/MeasurementPilot";
import OwnerAccessCard from "../components/settings/OwnerAccessCard";
import ReminderSettings from "../components/settings/ReminderSettings";
import StartScreenSetting from "../components/settings/StartScreenSetting";
import WearableSettings from "../components/settings/WearableSettings";
import { colors, radius, spacing } from "../theme";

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

const styles = StyleSheet.create({
  container: { gap: spacing.lg },
  group: {
    backgroundColor: colors.surface,
    borderRadius: radius.lg,
    paddingHorizontal: spacing.lg
  },
  divider: { height: StyleSheet.hairlineWidth, backgroundColor: colors.border }
});
