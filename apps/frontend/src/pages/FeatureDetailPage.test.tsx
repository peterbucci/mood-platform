import { fireEvent, render } from "@testing-library/react-native";

import { deleteFeature, getFeatureById, setFeatureLabel } from "../api/features";
import { createApiError } from "../api/errors";
import type { RootStackParamList } from "../router/AppRouter";
import type { FeatureRecord } from "../types/features";
import examples from "../utils/fixtures/wearableSignals.json";
import FeatureDetailPage from "./FeatureDetailPage";

jest.mock("../api/features");
jest.mock("@react-navigation/native", () => ({
  useFocusEffect: (effect: () => void) => require("react").useEffect(effect, [effect])
}));

const mockedGetFeatureById = jest.mocked(getFeatureById);
const mockedDeleteFeature = jest.mocked(deleteFeature);

function toSeconds(value: string): number {
  return Math.floor(new Date(value).getTime() / 1000);
}

const DETAIL_FEATURE: FeatureRecord = {
  createdAt: toSeconds("2026-03-07T18:05:00Z"),
  data: {
    activity: {
      active_zone_minutes: 69,
      calories_out_kcal: 906,
      steps_count: 4567
    },
    derived: {
      day_of_week: 6,
      weekday_flag: false
    },
    heart_rate: {
      resting_hr: 62
    },
    personal_baseline: {
      hrv_mean: 35.2
    },
    sleep: {
      sleep_efficiency: 91,
      total_sleep_minutes: 423
    }
  },
  extractorVersion: "v3.2.1",
  id: "feature-detail-1",
  label: {
    category: "calm",
    emotion: "Relaxed"
  },
  source: "fitbit-pipeline",
  sourceTimezone: "America/New_York",
  userId: "00000000-0000-0000-0000-000000000001",
  windowEnd: "2026-03-07T12:00:00Z",
  windowStart: "2026-03-07T00:00:00Z"
};

const UNLABELED_FEATURE: FeatureRecord = {
  ...DETAIL_FEATURE,
  id: "feature-detail-unlabeled",
  label: undefined
};

function makeProps(id: string) {
  const navigation = {
    navigate: jest.fn(),
    replace: jest.fn()
  } as never;

  return {
    navigation,
    route: {
      key: `FeatureDetail-${id}`,
      name: "FeatureDetail",
      params: { id }
    } as {
      key: string;
      name: "FeatureDetail";
      params: RootStackParamList["FeatureDetail"];
    }
  };
}

describe("FeatureDetailPage", () => {
  beforeEach(() => {
    jest.resetAllMocks();
  });

  it("opens a saved reading with a short summary and accessible, optional details", async () => {
    mockedGetFeatureById.mockResolvedValue(DETAIL_FEATURE);
    const props = makeProps(DETAIL_FEATURE.id);
    const screen = await render(<FeatureDetailPage {...props} />);
    expect(await screen.findByText("Calm · Relaxed")).toBeTruthy();
    expect(screen.getByText(/without a score/)).toBeTruthy();
    expect(mockedGetFeatureById).toHaveBeenCalledWith(DETAIL_FEATURE.id, expect.anything());
    expect(screen.getByText("Saved from Fitbit")).toBeTruthy();
    expect(screen.getByText("7 hr 3 min")).toBeTruthy();
    expect(screen.getByText("4,567 steps")).toBeTruthy();
    expect(screen.getByText("62 bpm resting")).toBeTruthy();
    expect(screen.queryByText("906 kcal")).toBeNull();
    expect(screen.queryByText("Sleep efficiency")).toBeNull();
    expect(screen.queryByText("America/New_York")).toBeNull();

    await fireEvent.press(screen.getByRole("button", { name: "Sleep", expanded: false }));
    expect(screen.getByText("Sleep efficiency")).toBeTruthy();
    expect(screen.getByText("91%")).toBeTruthy();
    await fireEvent.press(screen.getByRole("button", { name: "Sleep", expanded: true }));
    expect(screen.queryByText("Sleep efficiency")).toBeNull();

    await fireEvent.press(screen.getByRole("button", { name: "Activity" }));
    expect(screen.getByText("906 kcal")).toBeTruthy();

    await fireEvent.press(screen.getByRole("button", { name: "About the day" }));
    expect(screen.getByLabelText("Weekday, No")).toBeTruthy();
    expect(screen.getByLabelText("Day of week, Saturday")).toBeTruthy();
    await fireEvent.press(screen.getByRole("button", { name: "Source and coverage" }));
    expect(screen.getByText("America/New_York")).toBeTruthy();
    expect(screen.getByText("v3.2.1")).toBeTruthy();
    expect(screen.queryByText(/steps_count/)).toBeNull();
    expect(screen.queryByRole("button", { name: "Original data" })).toBeNull();
    expect(screen.queryByText(/userId/)).toBeNull();
    expect(screen.queryByRole("button", { name: /delete|edit|label/i })).toBeNull();
    expect(mockedDeleteFeature).not.toHaveBeenCalled();
    expect(setFeatureLabel).not.toHaveBeenCalled();
  });

  it("recognizes the backend archive fields without promoting an unknown score", async () => {
    mockedGetFeatureById.mockResolvedValue(examples.legacy);
    const screen = await render(<FeatureDetailPage {...makeProps(examples.legacy.id)} />);
    expect(await screen.findByText("1,234 steps")).toBeTruthy();
    expect(screen.getByText("72.5 bpm")).toBeTruthy();
    expect(screen.getByText("7 hr 8 min")).toBeTruthy();
    await fireEvent.press(screen.getByRole("button", { name: "Heart rate and recovery" }));
    expect(screen.getByText("Average heart rate")).toBeTruthy();
    expect(screen.queryByText(/experimental/i)).toBeNull();
    expect(screen.queryByText("7")).toBeNull();
  });

  it("does not claim an unsupported archive is empty or expose its raw fields", async () => {
    mockedGetFeatureById.mockResolvedValue({
      ...UNLABELED_FEATURE,
      data: { experimental_score: 893, notes: ["private"] }
    });
    const screen = await render(<FeatureDetailPage {...makeProps(UNLABELED_FEATURE.id)} />);
    expect(await screen.findByText("No supported readings to show.")).toBeTruthy();
    expect(screen.queryByText(/experimental|893|private/i)).toBeNull();
  });

  it("preserves zero steps and offers no editor for missing labels", async () => {
    mockedGetFeatureById.mockResolvedValue({
      ...UNLABELED_FEATURE,
      data: { activity: { steps_count: 0 } }
    });
    const screen = await render(<FeatureDetailPage {...makeProps(UNLABELED_FEATURE.id)} />);
    expect(await screen.findByText("No mood label was saved.")).toBeTruthy();
    expect(screen.getByText("0 steps")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /delete|edit|label/i })).toBeNull();
  });

  it("shows a missing reading without navigating to another record", async () => {
    mockedGetFeatureById.mockRejectedValue(createApiError({ message: "missing", status: 404 }));
    const screen = await render(<FeatureDetailPage {...makeProps("missing")} />);
    expect(await screen.findByText("This reading is no longer available.")).toBeTruthy();
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("handles an offline failure without leaking details and retries the same reading", async () => {
    mockedGetFeatureById
      .mockRejectedValueOnce(new Error("sensitive"))
      .mockResolvedValueOnce(DETAIL_FEATURE);
    const screen = await render(<FeatureDetailPage {...makeProps(DETAIL_FEATURE.id)} />);
    await fireEvent.press(await screen.findByText("Try again"));
    expect(screen.queryByText("sensitive")).toBeNull();
    expect(await screen.findByText("Calm · Relaxed")).toBeTruthy();
    expect(mockedGetFeatureById).toHaveBeenCalledTimes(2);
  });

  it("aborts a stale read when another link opens", async () => {
    mockedGetFeatureById
      .mockReturnValueOnce(new Promise(() => {}))
      .mockResolvedValueOnce(DETAIL_FEATURE);
    const screen = await render(<FeatureDetailPage {...makeProps("previous")} />);
    const signal = mockedGetFeatureById.mock.calls[0][1];
    expect(signal?.aborted).toBe(false);
    await screen.rerender(<FeatureDetailPage {...makeProps(DETAIL_FEATURE.id)} />);
    expect(signal?.aborted).toBe(true);
    expect(await screen.findByText("Calm · Relaxed")).toBeTruthy();
  });
});
