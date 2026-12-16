import { useCallback, useRef, useState } from "react";
import { useFocusEffect } from "@react-navigation/native";
import { Pressable, StyleSheet, Text, View } from "react-native";

import { useDiaryResource } from "../../hooks/useDiaryResource";
import { startDestinations, type StartDestination } from "../../router/destinations";
import { readStart, saveStart } from "../../router/startPreference";
import { colors, radius, spacing, typography } from "../../theme";
import AppButton from "../ui/AppButton";
import Icon from "../ui/Icon";
import InfoText from "../ui/InfoText";
import SettingsSection from "./SettingsSection";

export default function StartScreenSetting() {
  const { data: selected, setData, failed, retry } = useDiaryResource(readStart);
  const activeSave = useRef<Promise<void> | null>(null);
  const [saving, setSaving] = useState(false);
  const [saveFailed, setSaveFailed] = useState(false);

  useFocusEffect(
    useCallback(() => {
      setSaving(false);
      setSaveFailed(false);
      return () => {
        // A device write can finish after leaving Settings. On return, read the saved choice.
        activeSave.current = null;
      };
    }, [])
  );

  async function select(name: StartDestination) {
    if (activeSave.current || name === selected) return;
    const request = saveStart(name);
    activeSave.current = request;
    setSaving(true);
    setSaveFailed(false);
    try {
      await request;
      if (activeSave.current === request) setData(name);
    } catch {
      if (activeSave.current === request) setSaveFailed(true);
    } finally {
      if (activeSave.current === request) {
        activeSave.current = null;
        setSaving(false);
      }
    }
  }

  const choice = startDestinations.find(({ name }) => name === selected);
  return (
    <SettingsSection
      name="notebook"
      title="Start screen"
      summary={
        failed
          ? "Could not load your choice"
          : saving
            ? "Saving..."
            : (choice?.label ?? "Loading...")
      }
      disabled={saving || (!choice && !failed)}
      warning={failed || saveFailed}
    >
      {failed ? (
        <AppButton label="Try again" variant="outline" onPress={retry} />
      ) : choice ? (
        <>
          <InfoText>Choose which screen opens first on this device.</InfoText>
          {saveFailed && (
            <Text accessibilityRole="alert" style={styles.error}>
              Could not save your choice. Tap a screen to try again.
            </Text>
          )}
          <View accessibilityRole="radiogroup" accessibilityLabel="Start screen">
            {startDestinations.map(({ name, label, icon }) => {
              const checked = name === selected;
              return (
                <Pressable
                  key={name}
                  accessibilityRole="radio"
                  accessibilityLabel={label}
                  accessibilityState={{ checked, disabled: saving }}
                  disabled={saving}
                  onPress={() => void select(name)}
                  style={({ pressed }) => [
                    styles.row,
                    checked && styles.selected,
                    pressed && styles.pressed
                  ]}
                >
                  <Icon name={icon} size={19} />
                  <Text style={[styles.label, checked && styles.active]}>{label}</Text>
                  {checked && <Icon name="check" />}
                </Pressable>
              );
            })}
          </View>
        </>
      ) : null}
    </SettingsSection>
  );
}

const styles = StyleSheet.create({
  row: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.md,
    minHeight: 48,
    borderRadius: radius.md,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm
  },
  label: { ...typography.body, flex: 1, color: colors.textPrimary },
  active: { ...typography.bodyStrong, color: colors.primaryStrong },
  selected: { backgroundColor: colors.primarySurface },
  pressed: { opacity: 0.65 },
  error: { ...typography.body, color: colors.dangerText }
});
