import { StyleSheet, View } from "react-native";
import Svg, { Path } from "react-native-svg";

import { colors } from "../../theme";

// A single stroke style keeps icons legible at both tab and row sizes.
const paths = {
  book: "M12 6Q7 3 2 5V20Q7 18 12 21Q17 18 22 20V5Q17 3 12 6V21",
  trends: "M3 4V20H21 M6 14L11 9L15 13L21 6 M16 6H21V11",
  health: "M3.5 12C-2 3 8 0 12 6C16 0 26 3 20.5 12L12 21L7 16 M2 12H7L9 9L12 15L14 12H18",
  settings:
    "M9.5 4L10 2H14L14.5 4L17 5.5L19 5L21 8.5L19.5 10V14L21 15.5L19 19L17 18.5L14.5 20L14 22H10L9.5 20L7 18.5L5 19L3 15.5L4.5 14V10L3 8.5L5 5L7 5.5Z M15.5 12A3.5 3.5 0 1 1 8.5 12A3.5 3.5 0 1 1 15.5 12Z",
  plus: "M5 12H19 M12 5V19",
  close: "M6 6L18 18 M18 6L6 18",
  check: "M4 12L9 17L20 6",
  "chevron-right": "M9 5L16 12L9 19",
  "chevron-left": "M15 5L8 12L15 19",
  "chevron-down": "M5 9L12 16L19 9",
  sunrise: "M2 17H22 M5 21H19 M7 17A5 5 0 0 1 17 17 M12 8V3 M9 6L12 3L15 6 M4 10L6 12 M20 10L18 12",
  sun: "M17 12A5 5 0 1 1 7 12A5 5 0 1 1 17 12Z M2 12H4 M20 12H22 M12 2V4 M12 20V22 M5 5L6.5 6.5 M17.5 17.5L19 19 M19 5L17.5 6.5 M6.5 17.5L5 19",
  moon: "M20.5 14A9 9 0 0 1 10 3.5A9 9 0 1 0 20.5 14Z",
  "cloud-off": "M3 3L21 21 M8 8Q6 9 6 12A3.5 3.5 0 0 0 6 19H18 M11 6Q17 5 18 11Q23 12 21 16",
  info: "M22 12A10 10 0 1 1 2 12A10 10 0 1 1 22 12 M12 11V16 M12 7.5V8",
  help: "M22 12A10 10 0 1 1 2 12A10 10 0 1 1 22 12 M9 9A3 3 0 1 1 13 12Q12 12.5 12 14 M12 17V17.2",
  watch:
    "M8 5L9 2H15L16 5 M8 19L9 22H15L16 19 M5 9Q5 5 9 5H15Q19 5 19 9V15Q19 19 15 19H9Q5 19 5 15Z M12 8V12L15 14",
  bell: "M4 17H20Q18 14 18 11V9A6 6 0 1 0 6 9V11Q6 14 4 17Z M10 20Q12 23 14 20",
  lock: "M5 10H19V21H5Z M8 10V7A4 4 0 0 1 16 7V10 M12 14V17",
  clipboard: "M9 4H5V22H19V4H15 M9 2H15V6H9Z M9 11H15 M9 15H13",
  notebook: "M5 3H20V21H5Z M3 8H7 M3 12H7 M3 16H7 M11 8H16 M11 12H15",
  edit: "M16 4L20 8 M4 20L9 19L21 7L17 3L5 15Z",
  trash: "M3 6H21 M9 6V3H15V6 M6 6L7 21H17L18 6 M10 10V17 M14 10V17",
  archive: "M3 4H21V9H3Z M5 9V20H19V9 M10 13H14",
  clock: "M22 12A10 10 0 1 1 2 12A10 10 0 1 1 22 12 M12 6V12L16 14"
};

export type IconName = keyof typeof paths;

type Props = { name: IconName; size?: number; color?: string };

export default function Icon({ name, size = 20, color = colors.primary }: Props) {
  return (
    <Svg width={size} height={size} viewBox="0 0 24 24" accessible={false} aria-hidden>
      <Path
        d={paths[name]}
        stroke={color}
        fill="none"
        strokeWidth={1.85}
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </Svg>
  );
}

const tones = {
  mint: [colors.primarySurface, colors.primary],
  peach: [colors.peachSurface, colors.peachText],
  blue: [colors.skySurface, colors.skyText],
  purple: [colors.irisSurface, colors.irisText]
} as const;

export function IconBadge({ name, tone = "mint" }: { name: IconName; tone?: keyof typeof tones }) {
  const [backgroundColor, color] = tones[tone];
  return (
    <View style={[styles.badge, { backgroundColor }]}>
      <Icon name={name} size={22} color={color} />
    </View>
  );
}

const styles = StyleSheet.create({
  badge: { width: 42, height: 42, borderRadius: 21, alignItems: "center", justifyContent: "center" }
});
