export type Dimension = "pleasantness" | "activation" | "energy" | "stress";
export type Rating = 1 | 2 | 3 | 4 | 5 | 6 | 7;
export type ContextField = "activity" | "social" | "location";

export type Answers = Record<Dimension, Rating | null> &
  Record<ContextField, string | null> & {
    emotions: string[];
    note: string | null;
  };

export type Submission = Answers & {
  readonly questionnaire_version: string;
  client_event_id: string;
  observed_at: string;
  answered_at: string;
  time_zone: string;
} & ({ source: "personal"; prompt_id: null } | { source: "prompt"; prompt_id: string });

export type DiaryEntry = Answers & {
  id: string;
  client_event_id?: string | null;
  schema_version: 0 | 1;
  questionnaire_version: string | null;
  source: "personal" | "prompt" | "retrospective" | "legacy" | null;
  observed_at: string;
  time_zone: string | null;
  revision: number;
  complete: boolean;
  label_category_key: string | null;
  label_emotion: string | null;
};
