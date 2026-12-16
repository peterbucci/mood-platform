import { act, fireEvent, render } from "@testing-library/react-native";
import { useNavigation } from "@react-navigation/native";

import { getFeatures } from "../api/features";
import { deleteRequest, getPendingRequestCount, getRequests } from "../api/requests";
import type { FeatureRequestRecord } from "../types/requests";
import RequestsPage from "./RequestsPage";

jest.mock("../api/requests");
jest.mock("../api/features");
jest.mock("@react-navigation/native", () => ({
  useFocusEffect: (effect: () => void) => require("react").useEffect(effect, [effect]),
  useNavigation: jest.fn()
}));

const mockedGetFeatures = jest.mocked(getFeatures);
const mockedDeleteRequest = jest.mocked(deleteRequest);
const mockedGetPendingRequestCount = jest.mocked(getPendingRequestCount);
const mockedGetRequests = jest.mocked(getRequests);

const mockedUseNavigation = jest.mocked(useNavigation);

const PENDING_REQUEST: FeatureRequestRecord = {
  createdAt: 1_772_800_000,
  featureId: null,
  id: "request-pending-1",
  source: "fitbit-pipeline",
  status: "pending",
  userId: "00000000-0000-0000-0000-000000000001"
};

const FULFILLED_REQUEST: FeatureRequestRecord = {
  createdAt: 1_772_800_100,
  featureId: "feature-fulfilled-1",
  id: "request-fulfilled-1",
  source: "fitbit-pipeline",
  status: "fulfilled",
  userId: "00000000-0000-0000-0000-000000000001"
};

const CANCELED_REQUEST: FeatureRequestRecord = {
  createdAt: 1_772_800_200,
  featureId: null,
  id: "request-canceled-1",
  source: "fitbit-pipeline",
  status: "canceled",
  userId: "00000000-0000-0000-0000-000000000001"
};

describe("RequestsPage", () => {
  const navigate = jest.fn();
  beforeEach(() => {
    jest.useFakeTimers();
    jest.resetAllMocks();
    mockedUseNavigation.mockReturnValue({ navigate } as never);
  });

  afterEach(() => {
    jest.useRealTimers();
  });

  it("shows saved request states without polling, deleting or loading unrelated readings", async () => {
    mockedGetRequests.mockResolvedValue([
      PENDING_REQUEST,
      CANCELED_REQUEST,
      PENDING_REQUEST,
      { ...FULFILLED_REQUEST, label: { category: "calm", emotion: "Relaxed" } }
    ]);
    const screen = await render(<RequestsPage />);
    expect(await screen.findByText("Unfinished · Fitbit")).toBeTruthy();
    expect(screen.getByText("Canceled · Fitbit")).toBeTruthy();
    expect(screen.getByText("Completed · Fitbit")).toBeTruthy();
    expect(screen.getByText("Calm · Relaxed")).toBeTruthy();
    const links = screen.getAllByRole("button");
    expect(links).toHaveLength(1);
    await fireEvent.press(links[0]);
    expect(navigate).toHaveBeenCalledWith("FeatureDetail", { id: FULFILLED_REQUEST.featureId });

    await act(async () => {
      jest.advanceTimersByTime(120000);
    });
    expect(mockedGetRequests).toHaveBeenCalledTimes(1);
    expect(mockedGetFeatures).not.toHaveBeenCalled();
    expect(mockedGetPendingRequestCount).not.toHaveBeenCalled();
    expect(mockedDeleteRequest).not.toHaveBeenCalled();
  });

  it("pages through older requests using a single extra row and can return to newer ones", async () => {
    mockedGetRequests
      .mockResolvedValueOnce(
        Array.from({ length: 21 }, (_, i) => ({
          ...PENDING_REQUEST,
          id: String(i)
        }))
      )
      .mockResolvedValueOnce([CANCELED_REQUEST])
      .mockResolvedValueOnce([PENDING_REQUEST]);
    const screen = await render(<RequestsPage />);
    await fireEvent.press(await screen.findByRole("button", { name: "Older requests" }));
    expect(await screen.findByText("Canceled · Fitbit")).toBeTruthy();
    expect(mockedGetRequests).toHaveBeenNthCalledWith(2, 21, 20, expect.anything());
    expect(screen.queryByText("Older requests")).toBeNull();
    await fireEvent.press(screen.getByText("Newer requests"));
    expect(await screen.findByText("Unfinished · Fitbit")).toBeTruthy();
    expect(mockedGetRequests).toHaveBeenNthCalledWith(3, 21, 0, expect.anything());
  });

  it("retries an offline read on demand and can show empty history", async () => {
    mockedGetRequests.mockRejectedValueOnce(new Error("offline")).mockResolvedValueOnce([]);
    const screen = await render(<RequestsPage />);
    await fireEvent.press(await screen.findByText("Try again"));
    expect(await screen.findByText("No past requests to show.")).toBeTruthy();
    expect(mockedGetRequests).toHaveBeenCalledTimes(2);
  });

  it("cancels a pending read when leaving", async () => {
    mockedGetRequests.mockReturnValue(new Promise(() => {}));
    const screen = await render(<RequestsPage />);
    expect(screen.getByText("Loading past requests…")).toBeTruthy();
    const signal = mockedGetRequests.mock.calls[0][2];
    expect(signal?.aborted).toBe(false);
    await screen.unmount();
    expect(signal?.aborted).toBe(true);
  });
});
