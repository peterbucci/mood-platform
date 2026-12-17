import { act, fireEvent, render } from "@testing-library/react-native";
import { AppState, Dimensions } from "react-native";

import { getWatchCoverage, type WatchCoverage } from "../../api/diarySummary";
import WatchCoveragePanel from "./WatchCoveragePanel";

jest.mock("../../api/diarySummary");
let mockFocused = true;
jest.mock("@react-navigation/native", () => ({
  useFocusEffect: (effect: () => void) =>
    require("react").useEffect(() => (mockFocused ? effect() : undefined), [effect, mockFocused])
}));

const read = jest.mocked(getWatchCoverage);
const period = { start_date: "2026-12-11", end_date: "2026-12-17", time_zone: "America/New_York" };
const counts = { ...period, total: 3, steps: 2, heart_rate: 1, sleep: 0, pending: 1 };
const initialAppState = AppState.currentState;
const initialWindow = Dimensions.get("window");

function panel(days: 7 | 14 = 7) {
  const start_date = days === 7 ? period.start_date : "2026-12-04";
  return <WatchCoveragePanel summary={{ ...period, start_date, rows: [] }} days={days} />;
}

beforeEach(() => {
  mockFocused = true;
  read.mockReset();
  AppState.currentState = "active";
  Dimensions.set({ window: { ...initialWindow, width: 320, fontScale: 1.5 } });
});

afterEach(() => {
  AppState.currentState = initialAppState;
  Dimensions.set({ window: initialWindow });
});

it("only reads on expansion and labels each signal with its own check-in count", async () => {
  read.mockResolvedValue(counts);
  const screen = await render(panel());
  expect(read).not.toHaveBeenCalled();
  expect(screen.getByText("Available at check-in")).toBeTruthy();
  expect(screen.queryByText("Steps")).toBeNull();
  await fireEvent.press(screen.getByRole("button", { name: "Watch readings", expanded: false }));
  expect(await screen.findByLabelText("Steps, 2 of 3 check-ins")).toBeTruthy();
  expect(screen.getByLabelText("Heart rate, 1 of 3 check-ins")).toBeTruthy();
  expect(screen.getByLabelText("Sleep, 0 of 3 check-ins")).toBeTruthy();
  expect(screen.getByText(/synced later/)).toBeTruthy();
  expect(screen.getByText("Still processing 1 check-in.")).toBeTruthy();
  await screen.rerender(panel());
  expect(read).toHaveBeenCalledTimes(1);
  expect(read).toHaveBeenCalledWith(period, 7, expect.any(AbortSignal));
  await fireEvent.press(screen.getByRole("button", { name: "Watch readings", expanded: true }));
  expect(screen.queryByText("Steps")).toBeNull();
});

it("keeps complete and missing signals legible without relying on bar lengths", async () => {
  read.mockResolvedValue({ ...period, total: 1, pending: 0, steps: 1, heart_rate: 0, sleep: 1 });
  const screen = await render(panel());
  await fireEvent.press(screen.getByText("Available at check-in"));
  expect(await screen.findByLabelText("Heart rate, 0 of 1 check-in")).toBeTruthy();
  expect(screen.getByLabelText("Steps, 1 of 1 check-in")).toBeTruthy();
  expect(screen.getByLabelText("Sleep, 1 of 1 check-in")).toBeTruthy();
  expect(screen.getAllByText("1 of 1")).toHaveLength(2);
  expect(screen.getByText("0 of 1")).toBeTruthy();
  expect(screen.queryByText(/Still processing/)).toBeNull();
});

it("keeps a failed read distinct from an empty range and supports retry", async () => {
  read.mockRejectedValueOnce(new Error("private")).mockResolvedValueOnce({
    ...period,
    total: 0,
    steps: 0,
    heart_rate: 0,
    sleep: 0,
    pending: 0
  });
  const screen = await render(panel());
  await fireEvent.press(screen.getByText("Watch readings"));
  expect(await screen.findByText(/couldn't load/)).toBeTruthy();
  expect(screen.queryByText("private")).toBeNull();
  await fireEvent.press(screen.getByText("Try again"));
  expect(await screen.findByText(/No check-ins/)).toBeTruthy();
  expect(screen.queryByText("0 of 0")).toBeNull();
});

it("ignores late answers after a range change and stops reads on blur and collapse", async () => {
  let finish!: (counts: WatchCoverage) => void;
  read
    .mockReturnValueOnce(
      new Promise((resolve) => {
        finish = resolve;
      })
    )
    .mockResolvedValueOnce({ ...counts, start_date: "2026-12-04", total: 4 })
    .mockReturnValue(new Promise(() => {}));
  const screen = await render(panel());
  await fireEvent.press(screen.getByText("Watch readings"));
  expect(screen.getByText(/Loading/)).toBeTruthy();
  await screen.rerender(panel(14));
  expect(read.mock.calls[0][2].aborted).toBe(true);
  await act(async () => finish(counts));
  expect(screen.getByLabelText("Steps, 2 of 4 check-ins")).toBeTruthy();
  await screen.rerender(panel());
  mockFocused = false;
  await screen.rerender(panel());
  expect(read.mock.calls[2][2].aborted).toBe(true);
  mockFocused = true;
  await screen.rerender(panel());
  await fireEvent.press(screen.getByText("Watch readings"));
  expect(read.mock.calls[3][2].aborted).toBe(true);
});
