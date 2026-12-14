import type { ReactNode } from "react";
import { useNavigation } from "@react-navigation/native";
import type { NativeStackNavigationProp } from "@react-navigation/native-stack";
import { StyleSheet, Text, View } from "react-native";

import type { RootStackParamList } from "../../router/AppRouter";
import { colors, spacing, typography } from "../../theme";
import AppButton from "../ui/AppButton";

type HeaderProps = {
  appName?: string;
  children?: ReactNode;
};

export default function Header({ appName = "Mood Platform", children }: HeaderProps) {
  const navigation = useNavigation<NativeStackNavigationProp<RootStackParamList>>();
  return (
    <View style={styles.container}>
      <View style={styles.titleBlock}>
        <Text style={styles.title}>{appName}</Text>
        <AppButton label="Check in" onPress={() => navigation.navigate("QuickCapture")} />
      </View>
      {children}
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    borderBottomColor: colors.borderStrong,
    borderBottomWidth: 1,
    gap: spacing.sm,
    paddingBottom: spacing.md
  },
  title: {
    ...typography.title,
    color: colors.textPrimary
  },
  titleBlock: {
    alignItems: "center",
    flexDirection: "row",
    flexWrap: "wrap",
    gap: spacing.sm,
    justifyContent: "space-between"
  }
});
