describe("env configuration", () => {
  const originalApiBaseUrl = process.env.EXPO_PUBLIC_API_BASE_URL;

  beforeEach(() => {
    jest.resetModules();
  });

  afterEach(() => {
    if (originalApiBaseUrl) {
      process.env.EXPO_PUBLIC_API_BASE_URL = originalApiBaseUrl;
    } else {
      delete process.env.EXPO_PUBLIC_API_BASE_URL;
    }
  });

  it("loads and normalizes API base URL from env", () => {
    process.env.EXPO_PUBLIC_API_BASE_URL = "https://moodbackend.ngrok.app/";

    jest.isolateModules(() => {
      // eslint-disable-next-line @typescript-eslint/no-var-requires
      const env = require("./env");
      expect(env.API_BASE_URL).toBe("https://moodbackend.ngrok.app");
    });
  });

  it("throws a clear error when API base URL is missing or empty", () => {
    process.env.EXPO_PUBLIC_API_BASE_URL = "   ";

    expect(() =>
      jest.isolateModules(() => {
        // eslint-disable-next-line @typescript-eslint/no-var-requires
        require("./env");
      })
    ).toThrow("Missing EXPO_PUBLIC_API_BASE_URL");
  });

  it.each([
    "http://api.example.test",
    "http://localhost.example.test",
    "https://name@api.example.test",
    "https://api.example.test?value=1",
    "https://api.example.test#fragment"
  ])("rejects unsafe base URLs such as %s", (value) => {
    process.env.EXPO_PUBLIC_API_BASE_URL = value;
    expect(() => jest.isolateModules(() => require("./env"))).toThrow("EXPO_PUBLIC_API_BASE_URL");
  });

  it("throws a clear error when API base URL is invalid", () => {
    process.env.EXPO_PUBLIC_API_BASE_URL = "not-a-valid-url";

    expect(() =>
      jest.isolateModules(() => {
        // eslint-disable-next-line @typescript-eslint/no-var-requires
        require("./env");
      })
    ).toThrow("EXPO_PUBLIC_API_BASE_URL must be a valid absolute URL");
  });
});

describe("demo build", () => {
  const env = process.env;
  const location = Object.getOwnPropertyDescriptor(globalThis, "location");
  const origin = "http://127.0.0.1:8095";

  afterEach(() => {
    process.env = env;
    if (location) Object.defineProperty(globalThis, "location", location);
    else Reflect.deleteProperty(globalThis, "location");
    jest.restoreAllMocks();
  });

  function load(platform: string, page: string, api: string) {
    process.env = { ...env, EXPO_PUBLIC_DIARY_DEMO: "1", EXPO_PUBLIC_API_BASE_URL: api };
    Object.defineProperty(globalThis, "location", {
      configurable: true,
      value: { origin: page }
    });
    jest.isolateModules(() => {
      jest.replaceProperty(require("react-native").Platform, "OS", platform);
      expect(require("./env").DIARY_DEMO).toBe(true);
    });
  }

  it("allows only the local web build with its same-origin API", () => {
    load("web", origin, `${origin}/api`);
    expect(() => load("ios", origin, `${origin}/api`)).toThrow("diary demo");
    expect(() => load("web", origin, "https://example.test/api")).toThrow("diary demo");
    expect(() => load("web", "https://example.test", `${origin}/api`)).toThrow("diary demo");
    expect(() => load("web", origin, origin)).toThrow("diary demo");
  });
});
