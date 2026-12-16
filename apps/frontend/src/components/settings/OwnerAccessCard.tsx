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
import InfoText from "../ui/InfoText";
import SettingsSection from "./SettingsSection";

type Props = {
  onAccessChange: (available: boolean) => void;
  onForget?: () => void;
  startWithAccess?: boolean;
};

export default function OwnerAccessCard({ onAccessChange, onForget, startWithAccess }: Props) {
  const { accessChanged } = usePendingCheckIns();
  const reminders = useReminders();
  const [candidate, setCandidate] = useState("");
  const [enrolled, setEnrolled] = useState<boolean | null>(null);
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
        if (active) {
          setEnrolled(false);
          onAccessChange(false);
          setError("Unable to read the key on this device.");
        }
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
    if (busy || (save && !candidate.trim())) return;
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

  if (enrolled === null) {
    return (
      <View style={styles.loading}>
        <InfoText>Checking diary access…</InfoText>
      </View>
    );
  }

  return (
    <SettingsSection
      key={enrolled ? "saved" : "missing"}
      name="lock"
      title="Diary access"
      summary={notice || (enrolled ? "Key saved on this device" : "Enter your owner key")}
      initiallyOpen={!enrolled || startWithAccess}
      onCollapse={() => setCandidate("")}
      disabled={busy}
    >
      <InfoText>
        {enrolled
          ? "If your owner key changed, enter the new one here. Forgetting it closes open entries and clears unsaved drafts. Check-ins already saved on this phone stay protected until you reconnect."
          : "Enter the key from your private server to use your diary."}
        {Platform.OS === "web" ? " Web access lasts until you reload or close this tab." : ""}
      </InfoText>
      <InfoText tone="helper">Diary server · {API_BASE_URL}</InfoText>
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
      {error && (
        <Text accessibilityRole="alert" style={styles.error}>
          {error}
        </Text>
      )}
    </SettingsSection>
  );
}

const styles = StyleSheet.create({
  loading: { paddingVertical: spacing.lg },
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
  error: { ...typography.body, color: colors.dangerText }
});
