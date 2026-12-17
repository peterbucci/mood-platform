import { API_BASE_URL, DIARY_DEMO } from "../config/env";
import type { ApiParseMode, ApiRequestOptions } from "../types/api";
import { createApiError, extractApiErrorCode, extractApiErrorMessage } from "./errors";
import { readOwnerKey, saveVerifiedKey, validOwnerKey } from "./ownerKey";

function normalizePath(path: string): string {
  return path.startsWith("/") ? path : `/${path}`;
}

export function buildApiUrl(path: string): string {
  return `${API_BASE_URL}${normalizePath(path)}`;
}

function toRequestInitHeaders(
  inputHeaders: HeadersInit | undefined,
  includeJsonContentType: boolean
): Headers {
  const headers = new Headers(inputHeaders ?? {});
  if (!headers.has("Accept")) {
    headers.set("Accept", "application/json");
  }
  if (includeJsonContentType && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  return headers;
}

async function parseResponseBody(response: Response, mode: ApiParseMode): Promise<unknown> {
  if (mode === "none") {
    return null;
  }

  const raw = await response.text();
  if (!raw.trim()) {
    return mode === "text" ? "" : null;
  }

  if (mode === "text") {
    return raw;
  }

  try {
    return JSON.parse(raw);
  } catch {
    if (response.ok) {
      throw createApiError({
        message: "Received malformed JSON response from API.",
        status: response.status,
        details: raw
      });
    }
    return raw;
  }
}

type InternalRequestOptions = ApiRequestOptions & {
  body?: unknown;
  method: "GET" | "POST" | "DELETE" | "PATCH" | "PUT";
  path: string;
};

// The server checks the candidate without sending any diary data. A failed rotation
// leaves the existing key intact. Never include the key in an error object or URL.
export async function verifyAndSaveOwnerKey(input: string): Promise<void> {
  if (DIARY_DEMO) throw createApiError({ message: "Owner access is disabled in the demo." });
  const key = input.trim();
  if (!validOwnerKey(key)) {
    throw createApiError({ message: "Use the 32 to 128 character key generated on your server." });
  }
  const response = await send("/owner/session", { method: "GET" }, key);
  if (response.status !== 204) {
    throw createApiError({ message: "Could not verify owner access. Check your server." });
  }
  await saveVerifiedKey(key);
}

async function send(path: string, init: RequestInit, key: string | null): Promise<Response> {
  const headers = toRequestInitHeaders(init.headers, init.body !== undefined);
  headers.delete("Authorization");
  if (key) headers.set("Authorization", `Bearer ${key}`);
  let response: Response;
  try {
    response = await fetch(buildApiUrl(path), {
      ...init,
      headers,
      credentials: "omit",
      redirect: "error",
      cache: "no-store"
    });
  } catch {
    throw createApiError({ message: "Network request failed." });
  }
  if (response.redirected || (response.status >= 300 && response.status < 400)) {
    throw createApiError({ message: "Use the final API server address without a redirect." });
  }
  if (response.status === 401) {
    if (DIARY_DEMO) throw createApiError({ message: "The demo server is unavailable." });
    throw createApiError({
      message: "Owner key rejected. Update it in Settings.",
      status: 401
    });
  }
  return response;
}

async function apiRequest<T>({
  method,
  path,
  body,
  allow404 = false,
  parseAs = "json",
  ...requestInit
}: InternalRequestOptions): Promise<T | null> {
  const publicProbe = method === "GET" && ["/health/live", "/health/ready"].includes(path);
  // The demo server supplies its own credentials. Keep live connections, enrollment
  // and historical provider routes outside the demo, even through a direct link.
  if (DIARY_DEMO && !/^\/api\/diary(?:\/|$)/.test(new URL(buildApiUrl(path)).pathname)) {
    throw createApiError({ message: "This action is unavailable in the demo." });
  }
  const key = publicProbe || DIARY_DEMO ? null : await readOwnerKey();
  if (!publicProbe && !DIARY_DEMO && !key) {
    throw createApiError({ message: "Add your owner key in Settings to continue.", status: 401 });
  }
  const response = await send(
    path,
    { ...requestInit, body: body === undefined ? undefined : JSON.stringify(body), method },
    key
  );

  if (allow404 && response.status === 404) {
    return null;
  }

  const payload = await parseResponseBody(response, parseAs);
  if (!response.ok) {
    throw createApiError({
      message: extractApiErrorMessage(payload) ?? `Request failed with status ${response.status}.`,
      status: response.status,
      code: extractApiErrorCode(payload),
      details: payload
    });
  }

  return payload as T;
}

export async function apiGet<T>(
  path: string,
  options: Omit<ApiRequestOptions, "method"> & { allow404: true }
): Promise<T | null>;
export async function apiGet<T>(
  path: string,
  options?: Omit<ApiRequestOptions, "method">
): Promise<T>;
export async function apiGet<T>(
  path: string,
  options?: Omit<ApiRequestOptions, "method">
): Promise<T | null> {
  return apiRequest<T>({
    ...options,
    method: "GET",
    path
  });
}

export async function apiPost<T>(
  path: string,
  body?: unknown,
  options?: Omit<ApiRequestOptions, "method">
): Promise<T> {
  const response = await apiRequest<T>({
    ...options,
    body,
    method: "POST",
    path
  });

  return response as T;
}

export async function apiDelete<T>(
  path: string,
  options?: Omit<ApiRequestOptions, "method">
): Promise<T> {
  const response = await apiRequest<T>({
    ...options,
    method: "DELETE",
    path
  });

  return response as T;
}

export async function apiPatch<T>(
  path: string,
  body?: unknown,
  options?: Omit<ApiRequestOptions, "method">
): Promise<T> {
  const response = await apiRequest<T>({
    ...options,
    body,
    method: "PATCH",
    path
  });

  return response as T;
}

export async function apiPut<T>(
  path: string,
  body?: unknown,
  options?: Omit<ApiRequestOptions, "method">
): Promise<T> {
  const response = await apiRequest<T>({
    ...options,
    body,
    method: "PUT",
    path
  });

  return response as T;
}
