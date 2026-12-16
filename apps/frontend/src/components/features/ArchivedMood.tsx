import type { MoodLabelValue } from "../../types/mood";
import { formatMoodCategory } from "../../utils/moodFormatting";
import InfoText from "../ui/InfoText";

// Keep the original words, including incomplete labels from older app versions.
export default function ArchivedMood({ label }: { label: MoodLabelValue }) {
  const category = formatMoodCategory(label?.category);
  const words = [category === "Unknown" ? label?.category : category, label?.emotion]
    .filter(Boolean)
    .join(" · ");
  return words ? <InfoText>{words}</InfoText> : null;
}
