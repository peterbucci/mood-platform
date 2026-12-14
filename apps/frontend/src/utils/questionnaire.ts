import registry from "../../../backend/app/questionnaires/registry.json";
import type { Answers, ContextField, Dimension } from "../types/diary";

// JSON widens keys to strings. Only bind controls supported by the diary storage schema.
const dimensions: readonly Dimension[] = ["pleasantness", "activation", "energy", "stress"];
const contextKeys: readonly ContextField[] = ["activity", "social", "location"];

function supportedKey<T extends string>(key: string, allowed: readonly T[]): T {
  const match = allowed.find((item) => item === key);
  if (!match) throw new Error("Unsupported questionnaire field.");
  return match;
}

function freezeDefinition(raw: (typeof registry.versions)[number]) {
  const questions = raw.questions.map((item) => {
    if (item.anchors.length !== 7) throw new Error("Unsupported questionnaire scale.");
    return Object.freeze({
      ...item,
      key: supportedKey(item.key, dimensions),
      anchors: Object.freeze([...item.anchors])
    });
  });
  const contexts = raw.contexts.map((item) =>
    Object.freeze({
      ...item,
      key: supportedKey(item.key, contextKeys),
      options: Object.freeze([...item.options])
    })
  );
  const required = raw.required_ratings.map((key) => supportedKey(key, dimensions));
  if (
    questions.length !== dimensions.length ||
    new Set(questions.map(({ key }) => key)).size !== dimensions.length ||
    new Set(required).size !== dimensions.length
  ) {
    throw new Error("Each questionnaire must cover the four diary ratings.");
  }
  return Object.freeze({
    ...raw,
    questions: Object.freeze(questions),
    contexts: Object.freeze(contexts),
    emotions: Object.freeze([...raw.emotions]),
    required_ratings: Object.freeze(required)
  });
}

export type QuestionnaireDefinition = ReturnType<typeof freezeDefinition>;

const releases = registry.versions.map(freezeDefinition);
const activeVersion = registry.current;
if (new Set(releases.map(({ version }) => version)).size !== releases.length) {
  throw new Error("Duplicate questionnaire version.");
}

export function questionnaireFor(version: string | null): QuestionnaireDefinition | undefined {
  return releases.find((item) => item.version === version);
}

export function currentQuestionnaire(): QuestionnaireDefinition {
  const active = questionnaireFor(activeVersion);
  if (!active) throw new Error("Missing current questionnaire.");
  return active;
}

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
