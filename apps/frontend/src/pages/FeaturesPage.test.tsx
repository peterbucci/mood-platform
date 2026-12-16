import { fireEvent, render } from "@testing-library/react-native";
import { useNavigation } from "@react-navigation/native";

import { createApiError } from "../api/errors";
import { deleteFeature, getFeatures, setFeatureLabel } from "../api/features";
import type { FeatureRecord } from "../types/features";
import FeaturesPage from "./FeaturesPage";

jest.mock("../api/features");
jest.mock("@react-navigation/native", () => ({
  useFocusEffect: (effect: () => void) => require("react").useEffect(effect, [effect]),
  useNavigation: jest.fn()
}));

const mockedGetFeatures = jest.mocked(getFeatures);
const mockedUseNavigation = jest.mocked(useNavigation);

function toSeconds(value: string): number {
  return Math.floor(new Date(value).getTime() / 1000);
}

const FEATURE_A: FeatureRecord = {
  createdAt: toSeconds("2026-03-07T18:00:00Z"),
  data: {
    activity: { steps: 1200 },
    derived: { dayOfWeek: 2 }
  },
  id: "95776547-ffb2-400f-8320-b62d9f42d470",
  label: {
    category: "energized",
    emotion: "Cheerful"
  },
  source: "fitbit-pipeline",
  summaryMetadata: { quality: "good", completeness: 0.95 },
  userId: "00000000-0000-0000-0000-000000000001"
};

const FEATURE_B: FeatureRecord = {
  createdAt: toSeconds("2026-03-07T12:00:00Z"),
  data: {
    sleep: { total_sleep_minutes: 410 }
  },
  id: "b41cc562-8dab-4b43-9933-fcb2724986f1",
  label: {
    category: "calm",
    emotion: "Relaxed"
  },
  source: "fitbit-pipeline",
  userId: "00000000-0000-0000-0000-000000000001"
};

const FEATURE_C: FeatureRecord = {
  createdAt: toSeconds("2026-03-06T15:30:00Z"),
  data: {
    readiness: { score: 72 }
  },
  id: "0c08a1f8-8ae3-4940-b94d-bf3f0d92f4ac",
  label: {
    category: "calm",
    emotion: "Peaceful"
  },
  source: "fitbit-pipeline",
  userId: "00000000-0000-0000-0000-000000000001"
};

const FEATURE_D: FeatureRecord = {
  createdAt: toSeconds("2026-03-04T09:15:00Z"),
  data: {
    sleep: { total_sleep_minutes: 390 }
  },
  id: "96da332e-0e10-4e4c-a1d1-9872fb84cb18",
  source: "fitbit-pipeline",
  userId: "00000000-0000-0000-0000-000000000001"
};

describe("FeaturesPage", () => {
  const navigate = jest.fn();
  beforeEach(() => {
    jest.resetAllMocks();
    mockedUseNavigation.mockReturnValue({ navigate } as never);
  });

  it("opens past readings in date order and preserves unscored labels", async () => {
    mockedGetFeatures.mockResolvedValue([FEATURE_C, FEATURE_B, FEATURE_A, FEATURE_A, FEATURE_D]);
    const screen = await render(<FeaturesPage />);
    expect(await screen.findByText("Energized · Cheerful")).toBeTruthy();
    expect(screen.getByText("Calm · Relaxed")).toBeTruthy();
    expect(screen.getByText("Calm · Peaceful")).toBeTruthy();
    expect(screen.getByText(/Mood labels have no score/)).toBeTruthy();
    expect(screen.getAllByText("Fitbit")).toHaveLength(4);
    const links = screen.getAllByRole("button");
    expect(links).toHaveLength(4);
    await fireEvent.press(links[0]);
    expect(navigate).toHaveBeenCalledWith("FeatureDetail", { id: FEATURE_A.id });
    await fireEvent.press(links[3]);
    expect(navigate).toHaveBeenCalledWith("FeatureDetail", { id: FEATURE_D.id });
    expect(deleteFeature).not.toHaveBeenCalled();
    expect(setFeatureLabel).not.toHaveBeenCalled();
  });

  it("preserves unfamiliar or incomplete mood text without inventing a score", async () => {
    mockedGetFeatures.mockResolvedValue([
      { ...FEATURE_A, label: { category: "Mixed", emotion: "Curious" } },
      { ...FEATURE_B, label: { emotion: "Bittersweet" } }
    ]);
    const screen = await render(<FeaturesPage />);
    expect(await screen.findByText("Mixed · Curious")).toBeTruthy();
    expect(screen.getByText("Bittersweet")).toBeTruthy();
    expect(screen.queryByText(/\/10|\/5|Unknown/)).toBeNull();
  });

  it("offers a retry after access is restored and handles empty history", async () => {
    mockedGetFeatures
      .mockRejectedValueOnce(createApiError({ status: 401, message: "private" }))
      .mockResolvedValueOnce([]);
    const screen = await render(<FeaturesPage />);
    expect(await screen.findByText(/Check your owner key in Settings/)).toBeTruthy();
    expect(screen.queryByText("private")).toBeNull();
    await fireEvent.press(screen.getByText("Try again"));
    expect(await screen.findByText("No past readings to show.")).toBeTruthy();
  });
});
