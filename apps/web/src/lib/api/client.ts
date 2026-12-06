const API_BASE = (process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000/api/v1").replace(/\/$/, "");

export type ApiErrorBody = {
  error?: { code?: string; message?: string; request_id?: string; details?: unknown };
};

export class ApiError extends Error {
  status: number;
  code: string;
  requestId?: string;
  details?: unknown;

  constructor(status: number, body: ApiErrorBody) {
    super(body.error?.message ?? "The request could not be completed.");
    this.name = "ApiError";
    this.status = status;
    this.code = body.error?.code ?? "request_failed";
    this.requestId = body.error?.request_id;
    this.details = body.error?.details;
  }
}

let accessToken: string | null = null;
let refreshInFlight: Promise<string | null> | null = null;

export function setAccessToken(token: string | null): void {
  accessToken = token;
}

export function getAccessToken(): string | null {
  return accessToken;
}

async function refreshAccessToken(): Promise<string | null> {
  if (!refreshInFlight) {
    refreshInFlight = fetch(`${API_BASE}/auth/refresh`, {
      method: "POST",
      credentials: "include",
      headers: { "Content-Type": "application/json" },
    })
      .then(async (response) => {
        if (!response.ok) return null;
        const payload = (await response.json()) as { access_token?: string };
        const token = payload.access_token ?? null;
        setAccessToken(token);
        return token;
      })
      .catch(() => null)
      .finally(() => {
        refreshInFlight = null;
      });
  }
  return refreshInFlight;
}

async function decode<T>(response: Response): Promise<T> {
  if (response.status === 204) return undefined as T;
  if (!response.ok) throw await toApiError(response);
  const payload: unknown = await response.json().catch(() => null);
  return payload as T;
}

async function toApiError(response: Response): Promise<ApiError> {
  const payload: unknown = await response.json().catch(() => null);
  return new ApiError(response.status, (payload ?? {}) as ApiErrorBody);
}

export type RequestOptions = Omit<RequestInit, "body"> & { body?: unknown; authenticated?: boolean };

async function send(path: string, options: RequestOptions): Promise<Response> {
  const { authenticated = true, headers, body, ...init } = options;
  const request = async (token: string | null) => {
    const requestHeaders = new Headers(headers);
    if (body !== undefined && !(body instanceof FormData)) {
      requestHeaders.set("Content-Type", "application/json");
    }
    if (authenticated && token) requestHeaders.set("Authorization", `Bearer ${token}`);
    return fetch(`${API_BASE}${path}`, {
      ...init,
      headers: requestHeaders,
      credentials: "include",
      body: body === undefined ? undefined : body instanceof FormData ? body : JSON.stringify(body),
    });
  };

  let token = authenticated ? accessToken : null;
  if (authenticated && !token) token = await refreshAccessToken();
  let response = await request(token);
  if (response.status === 401 && authenticated) {
    setAccessToken(null);
    token = await refreshAccessToken();
    if (token) response = await request(token);
  }
  return response;
}

export async function apiRequest<T>(path: string, options: RequestOptions = {}): Promise<T> {
  return decode<T>(await send(path, options));
}

/**
 * POST that returns the raw response for a server-sent-event stream. Errors that happen before
 * the stream starts (401, 429, 503, 409) are thrown as ApiError like any other request.
 */
export async function apiStream(path: string, body: unknown, signal?: AbortSignal): Promise<Response> {
  const response = await send(path, { method: "POST", body, signal, headers: { Accept: "text/event-stream" } });
  if (!response.ok) throw await toApiError(response);
  return response;
}

export async function apiDownload(
  path: string,
  options: RequestOptions = {},
): Promise<{ blob: Blob; filename: string }> {
  const response = await send(path, options);
  if (!response.ok) throw await toApiError(response);
  const contentDisposition = response.headers.get("Content-Disposition") ?? "";
  const filename = contentDisposition.match(/filename="([\w.-]+)"/i)?.[1] ?? "resume.pdf";
  return { blob: await response.blob(), filename };
}

export function apiUrl(path: string): string {
  return `${API_BASE}${path}`;
}
