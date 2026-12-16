import { ScrollView, StyleSheet, Text, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";

import { colors, radius, spacing, typography } from "../../theme";
import OwnerAccessCard from "../settings/OwnerAccessCard";

// Reuse the Settings form's local, server-bound key check. Only an explicit save goes online.
type Props = { checking: boolean; onAccessChange: (available: boolean) => void };

export default function DiaryAccess({ checking, onAccessChange }: Props) {
  return (
    <SafeAreaView style={styles.root}>
      <ScrollView
        automaticallyAdjustKeyboardInsets
        keyboardShouldPersistTaps="handled"
        contentContainerStyle={styles.content}
      >
        <View style={styles.column}>
          {!checking && (
            <Text accessibilityRole="header" style={styles.title}>
              Connect your diary
            </Text>
          )}
          <View style={styles.card}>
            <OwnerAccessCard onAccessChange={onAccessChange} startWithAccess />
          </View>
        </View>
      </ScrollView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: colors.background },
  content: { flexGrow: 1, justifyContent: "center", alignItems: "center", padding: spacing.xl },
  column: { width: "100%", maxWidth: 480, gap: spacing.lg },
  title: { ...typography.title, color: colors.textPrimary },
  card: { paddingHorizontal: spacing.lg, backgroundColor: colors.surface, borderRadius: radius.lg }
});
