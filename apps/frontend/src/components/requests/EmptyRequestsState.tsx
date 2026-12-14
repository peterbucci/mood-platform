import { StyleSheet, Text, View } from "react-native";

import { colors, spacing, typography } from "../../theme";

export default function EmptyRequestsState() {
  return (
    <View style={styles.container}>
      <Text style={styles.title}>No previous requests</Text>
      <Text style={styles.subtitle}>
        Use Check in to record how you feel. Your entries appear in Diary.
      </Text>
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    gap: spacing.xxs,
    minHeight: 88,
    justifyContent: "center"
  },
  subtitle: {
    ...typography.body,
    color: colors.textSecondary
  },
  title: {
    ...typography.cardTitle,
    color: colors.textPrimary
  }
});
