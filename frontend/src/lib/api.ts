import type { QueryClient } from "@tanstack/react-query";

/** An error from the API's error model (`{error: {code, message}}`), or a network failure. */
export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
    public extra: Record<string, unknown> = {},
  ) {
    super(message);
    this.name = "ApiError";
  }
}

export async function toApiError(res: Response): Promise<ApiError> {
  let body: { error?: { code?: string; message?: string } & Record<string, unknown> } = {};
  try {
    body = await res.json();
  } catch {
    /* not JSON: fall through to a generic message */
  }
  const { code = "http_error", message = `Request failed (${res.status})`, ...extra } = body.error ?? {};
  return new ApiError(res.status, code, message, extra);
}

function goToLogin(): void {
  const next = `${window.location.pathname}${window.location.search}`;
  window.location.assign(`/login?next=${encodeURIComponent(next)}`);
}

/** JSON request to the API (same origin; Next rewrites /api/* to the backend). */
export async function api<T = unknown>(path: string, init: RequestInit & { json?: unknown } = {}): Promise<T> {
  const { json, headers, ...rest } = init;
  const res = await fetch(path, {
    credentials: "include",
    ...rest,
    headers: { ...(json !== undefined ? { "content-type": "application/json" } : {}), ...headers },
    body: json !== undefined ? JSON.stringify(json) : rest.body,
  });
  if (res.status === 401 && !path.startsWith("/api/v1/auth/login")) {
    goToLogin();
  }
  if (!res.ok) {
    throw await toApiError(res);
  }
  if (res.status === 204) {
    return undefined as T;
  }
  return (await res.json()) as T;
}

/** End every session of this user on every device (a lost laptop, a shared machine). */
export async function signOutEverywhere(queryClient: QueryClient): Promise<void> {
  await fetch("/api/v1/auth/logout-all", { method: "POST", credentials: "include" }).catch(() => undefined);
  queryClient.clear();
  window.location.assign("/login");
}

/** Log out and drop every cached query, so nothing from the previous team survives. */
export async function switchTeam(queryClient: QueryClient): Promise<void> {
  await fetch("/api/v1/auth/logout", { method: "POST", credentials: "include" }).catch(() => undefined);
  queryClient.clear();
  window.location.assign("/login?switch=1");
}
