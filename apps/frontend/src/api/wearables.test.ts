import { API_BASE_URL } from "../config/env";
import { readOwnerKey } from "./ownerKey";
import { getWearableStatus, startGoogleHealth, unlinkGoogleHealth } from "./wearables";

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
      expect(await getWearableStatus(signal)).toEqual({ status });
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

  const partial = { google_health: true, status: "partial", granted: ["steps"] };
  const denied = { status: "denied" };
  const synced = {
    status: "ok",
    last_success_at: "2026-12-16T18:00:00.123456Z",
    latest_reading_at: "2026-12-16T12:59:00-05:00"
  };

  it("keeps only known setup codes, without credentials or raw diagnostics", async () => {
    const setup_issues = [
      "client_id",
      "client_secret",
      "redirect_uri",
      "encryption_key",
      "sync",
      "time_zone"
    ];
    const status = "invalid_settings";
    fetchMock.mockResolvedValue({
      ok: true,
      status: 200,
      text: async () =>
        JSON.stringify({ status, setup_issues, client_secret: "private", message: "private" })
    });
    expect(await getWearableStatus(new AbortController().signal)).toEqual({ status, setup_issues });
  });

  it.each(["reading", "sync", undefined])(
    "reads stale status with the optional cause %s",
    async (stale_reason) => {
      const steps = { ...synced, status: "stale", stale_reason };
      const payload = { ...partial, sync: { steps, heart_rate: denied, sleep: denied } };
      fetchMock.mockResolvedValue({
        ok: true,
        status: 200,
        text: async () => JSON.stringify(payload)
      });
      expect(await getWearableStatus(new AbortController().signal)).toEqual(payload);
    }
  );

  it("keeps only sync times for allowed readings and no raw provider fields", async () => {
    const sync = {
      steps: { ...synced, payload: "private" },
      heart_rate: { ...denied, latest_reading_at: synced.latest_reading_at },
      sleep: denied,
      other: { status: "private" }
    };
    fetchMock.mockResolvedValue({
      ok: true,
      status: 200,
      text: async () => JSON.stringify({ ...partial, sync })
    });
    expect(await getWearableStatus(new AbortController().signal)).toEqual({
      ...partial,
      sync: { steps: synced, heart_rate: denied, sleep: denied }
    });
  });

  it.each([
    null,
    { status: "invalid_settings", setup_issues: "sync" },
    { status: "invalid_settings", setup_issues: [] },
    { status: "invalid_settings", setup_issues: ["client_id", "client_id"] },
    { status: "invalid_settings", setup_issues: ["sync", "private diagnostic"] },
    { status: "invalid_settings", setup_issues: ["time_zone"], google_health: true },
    { ...partial, setup_issues: ["client_secret"] },
    { status: "demo", setup_issues: ["sync"] },
    ...[
      { ...synced, status: "stale", stale_reason: "private diagnostic" },
      { ...synced, stale_reason: "sync" },
      { ...synced, last_success_at: null },
      { ...synced, latest_reading_at: null },
      { ...synced, latest_reading_at: "2026-12-16T13:01:00-05:00" }
    ].map((steps) => ({ ...partial, sync: { steps, heart_rate: denied, sleep: denied } })),
    { ...partial, sync: {} },
    { ...partial, sync: { steps: synced, heart_rate: synced, sleep: denied } },
    { ...partial, sync: { steps: { status: "unknown" }, heart_rate: denied, sleep: denied } },
    {
      ...partial,
      sync: {
        steps: { ...synced, last_success_at: "yesterday" },
        heart_rate: denied,
        sleep: denied
      }
    },
    {
      ...partial,
      sync: {
        steps: { ...synced, latest_reading_at: "2026-12-16T17:00:00" },
        heart_rate: denied,
        sleep: denied
      }
    },
    { status: "demo", sync: { steps: synced, heart_rate: denied, sleep: denied } },
    { connected: true },
    { status: "unrecognized" },
    { status: "disconnected", google_health: "true", granted: [] },
    { status: "partial", granted: ["sleep"] },
    { status: "connected", google_health: true, granted: ["steps"] },
    { status: "partial", google_health: true, granted: ["steps", "steps"] },
    { status: "partial", google_health: true, granted: ["other"] },
    { status: "partial", google_health: true, granted: [] },
    { status: "demo", google_health: true, granted: [] },
    { status: "denied", google_health: true, granted: ["sleep"] }
  ])("rejects invalid payload %j", async (payload) => {
    fetchMock.mockResolvedValue({
      ok: true,
      status: 200,
      text: async () => JSON.stringify(payload)
    });
    await expect(getWearableStatus(new AbortController().signal)).rejects.toThrow(
      "Invalid wearable status."
    );
  });

  const url =
    "https://accounts.google.com/o/oauth2/v2/auth?scope=read%3Asteps+read%3Asleep&state=example";
  it.each([
    ["start", startGoogleHealth, { authorization_url: url }, url],
    ["unlink", unlinkGoogleHealth, { revocation: "confirmed" }, "confirmed"]
  ] as const)(
    "posts %s only to the diary server with owner access and no payload",
    async (path, action, payload, result) => {
      const { signal } = new AbortController();
      fetchMock.mockResolvedValue({
        ok: true,
        status: 200,
        text: async () => JSON.stringify(payload)
      });
      expect(await action(signal)).toBe(result);
      expect(fetchMock).toHaveBeenCalledTimes(1);
      const [target, init] = fetchMock.mock.calls[0];
      expect(target).toBe(API_BASE_URL + "/google-health/oauth/" + path);
      expect(init.headers.get("Authorization")).toBe("Bearer " + "t".repeat(32));
      expect(init).toMatchObject({ method: "POST", body: undefined, signal, redirect: "error" });
    }
  );

  it.each([
    null,
    url.replace("https:", "http:"),
    url.replace("google.com", "google.com.example.org"),
    url.replace("google.com", "google.com@example.org"),
    url.replace("/auth?", "/auth/../another?"),
    url + "#fragment",
    url + "\nprivate"
  ])("rejects unsafe browser destination %#", async (authorization_url) => {
    fetchMock.mockResolvedValue({
      ok: true,
      status: 200,
      text: async () => JSON.stringify({ authorization_url })
    });
    await expect(startGoogleHealth(new AbortController().signal)).rejects.toThrow(
      "Invalid Google sign-in link."
    );
  });

  it("requires an explicit revocation result", async () => {
    fetchMock.mockResolvedValue({ ok: true, status: 200, text: async () => "{}" });
    await expect(unlinkGoogleHealth(new AbortController().signal)).rejects.toThrow(
      "Invalid Google disconnect response."
    );
  });
});
