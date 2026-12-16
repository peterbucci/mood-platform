export {};

jest.mock("./ownerKey", () => ({ readOwnerKey: async () => "t".repeat(32) }));

type MockResponseOptions = {
  body?: unknown;
  status: number;
};

function createMockResponse({ body, status }: MockResponseOptions): Response {
  const rawBody = body === undefined ? "" : typeof body === "string" ? body : JSON.stringify(body);

  return {
    ok: status >= 200 && status < 300,
    status,
    text: jest.fn().mockResolvedValue(rawBody)
  } as unknown as Response;
}

describe("features api module", () => {
  beforeEach(() => {
    jest.resetModules();
    process.env.EXPO_PUBLIC_API_BASE_URL = "https://api.example.test";
    global.fetch = jest.fn();
  });

  it("returns null when latest feature endpoint returns 404", async () => {
    // eslint-disable-next-line @typescript-eslint/no-var-requires
    const { getLatestFeature } = require("./features");
    (global.fetch as jest.Mock).mockResolvedValueOnce(
      createMockResponse({ body: { detail: "No features found." }, status: 404 })
    );

    const latest = await getLatestFeature();
    expect(latest).toBeNull();
    expect(global.fetch).toHaveBeenCalledWith(
      "https://api.example.test/features/latest",
      expect.objectContaining({ method: "GET" })
    );
  });

  it("loads feature list and feature by id using expected paths", async () => {
    // eslint-disable-next-line @typescript-eslint/no-var-requires
    const { getFeatureById, getFeatures } = require("./features");
    (global.fetch as jest.Mock)
      .mockResolvedValueOnce(
        createMockResponse({
          body: {
            items: [
              {
                createdAt: 1_772_800_000,
                data: { steps: 1000 },
                id: "f-1",
                label: { category: "energized", emotion: "Happy" },
                source: "fitbit-pipeline",
                userId: "00000000-0000-0000-0000-000000000001"
              }
            ],
            limit: 20,
            offset: 0
          },
          status: 200
        })
      )
      .mockResolvedValueOnce(
        createMockResponse({
          body: {
            createdAt: 1_772_800_000,
            data: { steps: 1000 },
            id: "f-1",
            label: { category: "energized", emotionWord: "Happy" },
            source: "fitbit-pipeline",
            userId: "00000000-0000-0000-0000-000000000001"
          },
          status: 200
        })
      );

    const list = await getFeatures();
    const byId = await getFeatureById("f-1");

    expect(list).toHaveLength(1);
    expect(byId.id).toBe("f-1");
    expect(list[0]?.label).toEqual({ category: "energized", emotion: "Happy" });
    expect(byId.label).toEqual({ category: "energized", emotion: "Happy" });
    expect((global.fetch as jest.Mock).mock.calls[0][0]).toBe(
      "https://api.example.test/features?limit=20&offset=0"
    );
    expect((global.fetch as jest.Mock).mock.calls[1][0]).toBe(
      "https://api.example.test/features/f-1"
    );
  });

  it("keeps old links on the requested reading and forwards cancellation", async () => {
    // eslint-disable-next-line @typescript-eslint/no-var-requires
    const { getFeatureById } = require("./features");
    for (const id of ["", "latest", ".", "..", "../other", "a\\b"]) {
      await expect(getFeatureById(id)).rejects.toMatchObject({ status: 404 });
    }
    expect(global.fetch).not.toHaveBeenCalled();

    const { signal } = new AbortController();
    (global.fetch as jest.Mock).mockResolvedValueOnce(
      createMockResponse({
        body: { id: "other", userId: "u", createdAt: 1, source: "fitbit", data: {} },
        status: 200
      })
    );
    await expect(getFeatureById("f?x#y", signal)).rejects.toThrow("Invalid feature payload.");
    expect(global.fetch).toHaveBeenCalledWith(
      "https://api.example.test/features/f%3Fx%23y",
      expect.objectContaining({ method: "GET", signal })
    );
  });

  it("deletes feature using DELETE /features/{id}", async () => {
    // eslint-disable-next-line @typescript-eslint/no-var-requires
    const { deleteFeature } = require("./features");
    (global.fetch as jest.Mock).mockResolvedValueOnce(
      createMockResponse({ body: { id: "f-delete-1" }, status: 200 })
    );

    const response = await deleteFeature("f-delete-1");

    expect(response.id).toBe("f-delete-1");
    expect(global.fetch).toHaveBeenCalledWith(
      "https://api.example.test/features/f-delete-1",
      expect.objectContaining({ method: "DELETE" })
    );
  });

  it("sets feature mood label using POST /labels", async () => {
    // eslint-disable-next-line @typescript-eslint/no-var-requires
    const { setFeatureLabel } = require("./features");
    (global.fetch as jest.Mock).mockResolvedValueOnce(
      createMockResponse({
        body: {
          label: {
            category: "calm",
            emotion: "Relaxed"
          }
        },
        status: 200
      })
    );

    const label = await setFeatureLabel("f-1", "calm", "Relaxed");

    expect(label).toEqual({
      category: "calm",
      emotion: "Relaxed"
    });
    expect(global.fetch).toHaveBeenCalledWith(
      "https://api.example.test/labels",
      expect.objectContaining({
        body: JSON.stringify({
          category: "calm",
          emotionWord: "Relaxed",
          featureId: "f-1"
        }),
        method: "POST"
      })
    );
  });
});
