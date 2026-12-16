import { API_BASE_URL } from "../config/env";
import { readOwnerKey } from "./ownerKey";
import { getWearableStatus } from "./wearables";

jest.mock("./ownerKey", () => ({ readOwnerKey: jest.fn() }));

describe("wearable status", () => {
  const originalFetch = global.fetch;
  const fetchMock = jest.fn();

  beforeEach(() => {
    global.fetch = fetchMock.mockReset();
    jest.mocked(readOwnerKey).mockResolvedValue("t".repeat(32));
  });

  afterEach(() => {
    global.fetch = originalFetch;
  });

  it.each(["disconnected", "migration_required", "invalid_settings", "demo", "connected"])(
    "reads %s through the authenticated API without calling Fitbit",
    async (status) => {
      const { signal } = new AbortController();
      fetchMock.mockResolvedValue({
        ok: true,
        status: 200,
        text: async () => JSON.stringify({ status })
      });
      expect(await getWearableStatus(signal)).toBe(status);
      expect(fetchMock).toHaveBeenCalledTimes(1);
      const [url, init] = fetchMock.mock.calls[0];
      expect(url).toBe(API_BASE_URL + "/wearables/status");
      expect(init.method).toBe("GET");
      expect(init.headers.get("Authorization")).toBe("Bearer " + "t".repeat(32));
      expect(init.signal).toBe(signal);
    }
  );

  it("does not send a request before owner enrollment", async () => {
    jest.mocked(readOwnerKey).mockResolvedValue(null);
    await expect(getWearableStatus(new AbortController().signal)).rejects.toMatchObject({
      status: 401
    });
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it.each([null, { connected: true }, { status: "unrecognized" }])(
    "rejects invalid payload %j",
    async (payload) => {
      fetchMock.mockResolvedValue({
        ok: true,
        status: 200,
        text: async () => JSON.stringify(payload)
      });
      await expect(getWearableStatus(new AbortController().signal)).rejects.toThrow(
        "Invalid wearable status."
      );
    }
  );
});
