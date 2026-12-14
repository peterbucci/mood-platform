import type { Answers, ContextField, Dimension } from "../types/diary";
import { MOOD_TAXONOMY } from "./moodTaxonomy";

// Keep v1 in sync with research/questionnaires/v1.md. Future wording gets a new version.
export const questions = [
  {
    key: "pleasantness",
    title: "Pleasantness",
    question: "How pleasant or unpleasant do you feel right now?",
    hint: "Consider the positive or negative quality of the experience.",
    anchors: [
      "Extremely unpleasant",
      "Very unpleasant",
      "Slightly unpleasant",
      "Neutral",
      "Slightly pleasant",
      "Very pleasant",
      "Extremely pleasant"
    ]
  },
  {
    key: "activation",
    title: "Emotional activation",
    question: "How emotionally activated do you feel right now?",
    hint: "Consider how emotionally quiet or stimulated you feel. Excitement, restlessness and agitation can all involve high activation, regardless of how pleasant they feel.",
    anchors: [
      "Very low activation",
      "Low activation",
      "Slightly below moderate activation",
      "Moderate activation",
      "Slightly above moderate activation",
      "High activation",
      "Very high activation"
    ]
  },
  {
    key: "energy",
    title: "Energy",
    question: "How much energy do you feel you have available right now?",
    hint: "Consider the physical and mental resources you feel able to use for doing things.",
    anchors: [
      "Completely depleted",
      "Very little energy",
      "A little energy",
      "Moderate energy",
      "Quite a bit of energy",
      "A lot of energy",
      "Full of energy"
    ]
  },
  {
    key: "stress",
    title: "Stress",
    question: "How stressed do you feel right now?",
    hint: "Consider how much pressure or strain you feel.",
    anchors: [
      "Not at all stressed",
      "Very slightly stressed",
      "Slightly stressed",
      "Moderate stress",
      "Quite stressed",
      "Very stressed",
      "Extremely stressed"
    ]
  }
] as const satisfies readonly {
  key: Dimension;
  title: string;
  question: string;
  hint: string;
  anchors: readonly [string, string, string, string, string, string, string];
}[];

export const emotions = Object.values(MOOD_TAXONOMY).flat().sort();

export const contexts = [
  {
    key: "activity",
    title: "Activity",
    options: ["work", "study", "exercise", "travel", "meal", "rest", "other"]
  },
  {
    key: "social",
    title: "Company",
    options: ["alone", "family", "friends", "colleagues", "others"]
  },
  {
    key: "location",
    title: "Place",
    options: ["home", "work", "school", "outdoors", "transit", "other"]
  }
] as const satisfies readonly { key: ContextField; title: string; options: readonly string[] }[];

// Edits only send the mutable fields. Never spread a server record into a write.
export function initialAnswers(entry?: Answers): Answers {
  return {
    pleasantness: entry?.pleasantness ?? null,
    activation: entry?.activation ?? null,
    energy: entry?.energy ?? null,
    stress: entry?.stress ?? null,
    emotions: entry?.emotions ?? [],
    activity: entry?.activity ?? null,
    social: entry?.social ?? null,
    location: entry?.location ?? null,
    note: entry?.note ?? null
  };
}
