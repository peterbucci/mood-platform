import { useEffect, useRef, useState } from "react";
import { Platform, StyleSheet, Text, TextInput, View } from "react-native";

import { verifyAndSaveOwnerKey } from "../../api/client";
import { isApiError } from "../../api/errors";
import { forgetOwnerKey, readOwnerKey } from "../../api/ownerKey";
import { API_BASE_URL } from "../../config/env";
import { usePendingCheckIns } from "../../hooks/usePendingCheckIns";
import { useReminders } from "../../hooks/useReminders";
import { colors, radius, spacing, typography } from "../../theme";
import AppButton from "../ui/AppButton";
import AppCard from "../ui/AppCard";
import InfoText from "../ui/InfoText";
import SettingsSectionHeader from "./SettingsSectionHeader";

type Props = { onAccessChange: (available: boolean) => void; onForget?: () => void };

export default function OwnerAccessCard({ onAccessChange, onForget }: Props) {
  const { accessChanged } = usePendingCheckIns();
  const reminders = useReminders();
  const [candidate, setCandidate] = useState("");
  const [enrolled, setEnrolled] = useState(false);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const mounted = useRef(false);

  useEffect(() => {
    mounted.current = true;
    let active = true;
    void readOwnerKey()
      .then((key) => {
        if (!active) return;
        setEnrolled(Boolean(key));
        onAccessChange(Boolean(key));
      })
      .catch(() => {
        if (active) setError("Unable to read the key on this device.");
      })
      .finally(() => {
        if (active) setBusy(false);
      });
    return () => {
      mounted.current = false;
      active = false;
    };
  }, [onAccessChange]);

  async function update(save: boolean) {
    if (busy) return;
    setBusy(true);
    setError("");
    setNotice("");
    setCandidate("");
    try {
      if (save) {
        await verifyAndSaveOwnerKey(candidate);
        accessChanged(true);
        reminders.ownerChanged();
      } else {
        await forgetOwnerKey();
        accessChanged(false);
        reminders.ownerChanged();
        onForget?.();
      }
      if (!mounted.current) return;
      setEnrolled(save);
      onAccessChange(save);
      setNotice(save ? "Access verified." : "Key removed from this device.");
    } catch (reason) {
      if (mounted.current) {
        setError(isApiError(reason) ? reason.message : "Could not update owner access.");
      }
    } finally {
      if (mounted.current) setBusy(false);
    }
  }

  return (
    <AppCard>
      <SettingsSectionHeader title="Owner access" subtitle={API_BASE_URL} />
      <InfoText tone="helper">
        {enrolled
          ? "A key is saved. Enter a replacement after rotating it on the server. Forgetting it closes open entries and clears unsaved drafts on this device. Saved pending entries stay protected and sync when you reconnect."
          : "Enter the key from your private server to use your diary."}
        {Platform.OS === "web" ? " Web access lasts until you reload or close this tab." : ""}
      </InfoText>
      <TextInput
        accessibilityLabel="Owner key"
        autoCapitalize="none"
        autoComplete="off"
        autoCorrect={false}
        editable={!busy}
        onChangeText={setCandidate}
        onSubmitEditing={() => void update(true)}
        placeholder={enrolled ? "Replacement key" : "Owner key"}
        placeholderTextColor={colors.textMuted}
        secureTextEntry
        style={styles.input}
        value={candidate}
      />
      <View style={styles.actions}>
        <AppButton
          label="Verify and save"
          disabled={busy || !candidate.trim()}
          onPress={() => void update(true)}
        />
        {enrolled ? (
          <AppButton
            label="Forget key"
            disabled={busy}
            onPress={() => void update(false)}
            variant="outline"
          />
        ) : null}
      </View>
      {error || notice ? (
        <Text accessibilityLiveRegion="polite" style={error ? styles.error : styles.success}>
          {error || notice}
        </Text>
      ) : null}
    </AppCard>
  );
}

const styles = StyleSheet.create({
  input: {
    ...typography.body,
    color: colors.textPrimary,
    borderColor: colors.borderStrong,
    borderWidth: 1,
    borderRadius: radius.sm,
    padding: spacing.md,
    minHeight: 44
  },
  actions: { flexDirection: "row", flexWrap: "wrap", gap: spacing.sm },
  error: { ...typography.body, color: colors.dangerText },
  success: { ...typography.body, color: colors.successText }
});
