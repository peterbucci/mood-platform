import { fireEvent, render, waitFor } from "@testing-library/react-native";

import { apiDelete, apiGet, apiPatch } from "../api/client";
import { createApiError } from "../api/errors";
import type { DiaryEntry } from "../types/diary";
import { initialAnswers } from "../utils/questionnaire";
import DiaryPage from "./DiaryPage";
import DiaryEntryPage from "./DiaryEntryPage";

jest.mock("../api/client");
jest.mock("expo-crypto", () => ({ randomUUID: jest.fn() }));
jest.mock("@react-navigation/native", () => ({
  useFocusEffect: (effect: () => void) => require("react").useEffect(effect, [effect])
}));

const entry: DiaryEntry = {
  ...initialAnswers(),
  id: "1e095538-e928-470e-84b7-8e8722f08025",
  observed_at: "2026-05-03T12:15:00Z",
  time_zone: "America/New_York",
  schema_version: 1,
  questionnaire_version: "v1",
  revision: 1,
  complete: false,
  source: "personal",
  pleasantness: 6,
  label_category_key: null,
  label_emotion: null
};
const route = { key: "detail", name: "DiaryEntry" as const, params: { id: entry.id } };

beforeEach(() => {
  jest.resetAllMocks();
});

it("guides a new device to enrollment without reporting an empty diary", async () => {
  const navigation = { navigate: jest.fn() };
  jest
    .mocked(apiGet)
    .mockRejectedValueOnce(createApiError({ message: "Key required", status: 401 }));
  const screen = await render(
    <DiaryPage
      route={{ key: "list", name: "Diary", params: undefined }}
      navigation={navigation as never}
    />
  );
  await fireEvent.press(await screen.findByText("Open Settings"));
  expect(navigation.navigate).toHaveBeenCalledWith("Settings");
  expect(screen.queryByText("Use Check in to start your diary.")).toBeNull();
});

it("preserves legacy labels separately from ratings and opens an individual entry", async () => {
  const navigation = { navigate: jest.fn() };
  jest.mocked(apiGet).mockResolvedValueOnce([
    entry,
    {
      ...entry,
      id: "old",
      schema_version: 0,
      pleasantness: null,
      label_category_key: "calm",
      label_emotion: "Peaceful"
    }
  ]);
  const screen = await render(
    <DiaryPage
      route={{ key: "list", name: "Diary", params: undefined }}
      navigation={navigation as never}
    />
  );
  expect(await screen.findByText("Legacy entry")).toBeTruthy();
  expect(screen.getByText("calm · Peaceful")).toBeTruthy();
  await fireEvent.press(screen.getByText("Pleasantness 6"));
  expect(navigation.navigate).toHaveBeenCalledWith("DiaryEntry", { id: entry.id });
});

it("sends only mutable fields and the revision when correcting an entry", async () => {
  jest.mocked(apiGet).mockResolvedValueOnce(entry);
  jest.mocked(apiPatch).mockResolvedValueOnce({ ...entry, stress: 7, revision: 2 });
  const screen = await render(<DiaryEntryPage route={route} navigation={{} as never} />);
  await fireEvent.press(await screen.findByText("Correct entry"));
  await fireEvent.press(screen.getByLabelText("Stress, 7 of 7, Extremely stressed"));
  await fireEvent.press(screen.getByText("Save correction"));
  expect(apiPatch).toHaveBeenCalledWith(
    `/diary/${entry.id}`,
    {
      ...initialAnswers(entry),
      stress: 7,
      expected_revision: 1
    },
    expect.anything()
  );
  expect(await screen.findByText(/Revision 2/)).toBeTruthy();
});

it("returns to diary history from the entry without deleting it", async () => {
  const navigation = { popTo: jest.fn() };
  jest.mocked(apiGet).mockResolvedValueOnce(entry);
  const screen = await render(<DiaryEntryPage route={route} navigation={navigation as never} />);
  await fireEvent.press(await screen.findByText("View diary"));
  expect(navigation.popTo).toHaveBeenCalledWith("Diary");
  expect(apiDelete).not.toHaveBeenCalled();
});

it("requires confirmation before deleting and returns to history", async () => {
  const navigation = { popTo: jest.fn() };
  jest.mocked(apiGet).mockResolvedValueOnce(entry);
  jest.mocked(apiDelete).mockResolvedValueOnce(undefined);
  const screen = await render(<DiaryEntryPage route={route} navigation={navigation as never} />);
  await fireEvent.press(await screen.findByText("Delete entry"));
  expect(apiDelete).not.toHaveBeenCalled();
  await fireEvent.press(screen.getByText("Delete permanently"));
  await waitFor(() => expect(navigation.popTo).toHaveBeenCalledWith("Diary"));
  expect(apiDelete).toHaveBeenCalledWith(`/diary/${entry.id}`, expect.anything());
});
