import { fireEvent, render } from "@testing-library/react-native";

import { apiGet, apiPatch, apiPost } from "../api/client";
import { saveEntry } from "../api/diary";
import type { DiaryEntry, Submission } from "../types/diary";
import * as instruments from "../utils/questionnaire";
import DiaryEntryPage from "./DiaryEntryPage";
import DiaryPage from "./DiaryPage";
import QuickCapturePage from "./QuickCapturePage";

jest.mock("../api/client");
jest.mock("expo-crypto", () => ({ randomUUID: () => "112af780-37fa-4124-b1ad-64a273d21a84" }));
jest.mock("@react-navigation/native", () => ({
  useFocusEffect: (effect: () => void) => require("react").useEffect(effect, [effect])
}));
jest.mock("react-native-safe-area-context", () => ({ SafeAreaView: require("react-native").View }));

// Simulate a later app release without shipping a second pilot instrument.
jest.mock("../../../backend/app/questionnaires/registry.json", () => {
  const registry = jest.requireActual<
    typeof import("../../../backend/app/questionnaires/registry.json")
  >("../../../backend/app/questionnaires/registry.json");
  const original = registry.versions[0];
  const next = {
    ...original,
    version: "v2",
    personal_min_ratings: 1,
    note_max_length: 32,
    emotions: ["Curious"],
    contexts: original.contexts.map((item) =>
      item.key === "activity" ? { ...item, options: ["volunteer"] } : item
    ),
    questions: original.questions.map((item) =>
      item.key === "energy"
        ? {
            ...item,
            title: "Fixture energy",
            question: "Synthetic energy question?",
            anchors: item.anchors.map((anchor, i) => (i === 3 ? "Fixture midpoint" : anchor))
          }
        : item
    )
  };
  return { current: "v2", versions: [original, next] };
});

const entry: DiaryEntry = {
  ...instruments.initialAnswers(),
  id: "old",
  schema_version: 1,
  questionnaire_version: "v1",
  observed_at: "2026-12-14T15:01:00Z",
  time_zone: "UTC",
  revision: 1,
  complete: false,
  source: "personal",
  energy: 4,
  label_category_key: null,
  label_emotion: null
};

const capture = (
  <QuickCapturePage
    route={{ key: "capture", name: "QuickCapture", params: undefined }}
    navigation={{} as never}
  />
);

const promptId = "dc050094-4b53-4721-a665-0d5a8b8f9b0e";

function openReminder(questionnaireVersion: string) {
  return render(
    <QuickCapturePage
      route={{ key: "capture", name: "QuickCapture", params: { promptId, questionnaireVersion } }}
      navigation={{} as never}
    />
  );
}

afterEach(() => {
  jest.restoreAllMocks();
  jest.resetAllMocks();
});

it("keeps published definitions and nested choices immutable", () => {
  const release = instruments.currentQuestionnaire();
  expect(release.version).toBe("v2");
  expect(Object.isFrozen(release)).toBe(true);
  expect(Object.isFrozen(release.questions[0].anchors)).toBe(true);
  expect(Object.isFrozen(release.contexts[0].options)).toBe(true);
  expect(Object.isFrozen(release.emotions)).toBe(true);
  expect(Object.isFrozen(release.required_ratings)).toBe(true);
});

it("pins the displayed v1 draft across a release, a lost response and serialized replay", async () => {
  const v1 = instruments.questionnaireFor("v1")!;
  const active = jest.spyOn(instruments, "currentQuestionnaire").mockReturnValue(v1);
  const post = jest
    .mocked(apiPost)
    .mockRejectedValueOnce(new Error("Offline"))
    .mockResolvedValue({ id: "saved" });
  const screen = await render(capture);
  await fireEvent.press(screen.getByLabelText("Optional details"));
  active.mockRestore();
  expect(instruments.currentQuestionnaire().version).toBe("v2");
  await fireEvent.press(screen.getByLabelText("Activity, rest"));
  expect(screen.getByText("Moderate energy")).toBeTruthy();
  await fireEvent.press(screen.getByText("Save check-in"));
  const pending = JSON.stringify(post.mock.calls[0][1]);
  const payload: Submission = JSON.parse(pending);
  expect(payload).toMatchObject({ questionnaire_version: "v1", activity: "rest", energy: null });
  await fireEvent.press(await screen.findByText("Retry save"));
  expect(post.mock.calls[1][1]).toEqual(payload);
  await screen.unmount();
  await saveEntry(payload, new AbortController().signal);
  expect(JSON.stringify(post.mock.calls[2][1])).toBe(pending);
});

it("uses the new release's anchors, contexts, note limit and minimum on fresh capture", async () => {
  jest.mocked(apiPost).mockResolvedValue({ id: "saved" });
  const screen = await render(capture);
  expect(screen.getByText("Synthetic energy question?")).toBeTruthy();
  await fireEvent.press(screen.getByLabelText("Optional details"));
  await fireEvent.press(screen.getByLabelText("Activity, volunteer"));
  await fireEvent.press(screen.getByLabelText("Emotions, Curious"));
  expect(screen.getByLabelText("Notes")).toHaveProp("maxLength", 32);
  expect(screen.getByRole("button", { name: "Save check-in" })).toBeDisabled();
  await fireEvent.press(screen.getByLabelText("Fixture energy, 4 of 7, Fixture midpoint"));
  await fireEvent.press(screen.getByText("Save check-in"));
  expect(apiPost).toHaveBeenCalledWith(
    "/diary",
    expect.objectContaining({
      questionnaire_version: "v2",
      activity: "volunteer",
      emotions: ["Curious"],
      energy: 4
    }),
    expect.anything()
  );
});

it("opens and submits the scheduled v1 questionnaire after the app moves to v2", async () => {
  expect(instruments.currentQuestionnaire().version).toBe("v2");
  jest.mocked(apiPost).mockResolvedValueOnce({ id: "saved" });
  const screen = await openReminder("v1");
  expect(screen.queryByText("Synthetic energy question?")).toBeNull();
  await fireEvent.press(screen.getByLabelText("Energy, 4 of 7, Moderate energy"));
  await fireEvent.press(screen.getByLabelText("Pleasantness, 1 of 7, Extremely unpleasant"));
  await fireEvent.press(
    screen.getByLabelText("Emotional activation, 7 of 7, Very high activation")
  );
  await fireEvent.press(screen.getByLabelText("Stress, 4 of 7, Moderate stress"));
  await fireEvent.press(screen.getByText("Save check-in"));
  expect(await screen.findByText("Saved to your diary")).toBeTruthy();
  expect(apiPost).toHaveBeenCalledWith(
    "/diary",
    expect.objectContaining({
      prompt_id: promptId,
      source: "prompt",
      questionnaire_version: "v1",
      energy: 4
    }),
    expect.anything()
  );
});

it("asks for an update when the reminder's original questionnaire is unavailable", async () => {
  const screen = await openReminder("future");
  expect(screen.getByText(/Update the app to open the original questionnaire/)).toBeTruthy();
  expect(screen.queryByRole("radio")).toBeNull();
  expect(screen.queryByText("Save check-in")).toBeNull();
  expect(apiPost).not.toHaveBeenCalled();
});

it("summarizes each record with its own version in a mixed diary", async () => {
  jest
    .mocked(apiGet)
    .mockResolvedValueOnce([
      entry,
      { ...entry, id: "new", questionnaire_version: "v2" },
      { ...entry, id: "unknown", questionnaire_version: "future" }
    ]);
  const screen = await render(
    <DiaryPage
      route={{ key: "diary", name: "Diary", params: undefined }}
      navigation={{} as never}
    />
  );
  expect(await screen.findByText("Energy 4/7")).toBeTruthy();
  expect(screen.getByText("Fixture energy 4/7")).toBeTruthy();
  expect(screen.getByText("Update the app to view these ratings.")).toBeTruthy();
});

it.each([
  ["v1", "Moderate energy", "How much energy do you feel you have available right now?"],
  ["v2", "Fixture midpoint", "Synthetic energy question?"]
])("reads and edits %s using its original wording", async (version, anchor, wording) => {
  const original = { ...entry, questionnaire_version: version };
  jest.mocked(apiGet).mockResolvedValueOnce(original);
  jest.mocked(apiPatch).mockResolvedValueOnce({ ...original, revision: 2, stress: 7 });
  const screen = await render(
    <DiaryEntryPage
      route={{ key: "detail", name: "DiaryEntry", params: { id: entry.id } }}
      navigation={{} as never}
    />
  );
  await fireEvent.press(await screen.findByText("Entry details"));
  await fireEvent.press(screen.getByText("Technical details"));
  expect(screen.getByText("Questionnaire " + version)).toBeTruthy();
  expect(screen.getByLabelText(new RegExp("4 of 7, " + anchor))).toBeTruthy();
  expect(screen.getByText("4 / 7")).toBeTruthy();
  await fireEvent.press(screen.getByText("Correct entry"));
  expect(screen.getByText(wording)).toBeTruthy();
  await fireEvent.press(screen.getByLabelText("Stress, 7 of 7, Extremely stressed"));
  await fireEvent.press(screen.getByText("Save correction"));
  expect(jest.mocked(apiPatch).mock.calls[0][1]).not.toHaveProperty("questionnaire_version");
  expect(await screen.findByText(/Revision 2/)).toBeTruthy();
  expect(screen.getByText("Questionnaire " + version)).toBeTruthy();
});

it("never substitutes current anchors for an unknown version or edits its answers", async () => {
  jest.mocked(apiGet).mockResolvedValueOnce({ ...entry, questionnaire_version: "future" });
  const screen = await render(
    <DiaryEntryPage
      route={{ key: "detail", name: "DiaryEntry", params: { id: entry.id } }}
      navigation={{} as never}
    />
  );
  expect(await screen.findByText(/Update the app/)).toBeTruthy();
  expect(screen.queryByText(/4 \/ 7/)).toBeNull();
  expect(screen.queryByText("Correct entry")).toBeNull();
});
