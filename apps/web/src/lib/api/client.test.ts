import { afterEach, describe, expect, it, vi } from "vitest";
import { apiDownload, apiRequest, getAccessToken, setAccessToken } from "./client";

afterEach(() => {
  setAccessToken(null);
  vi.unstubAllGlobals();
});

describe("typed API client", () => {
  it("refreshes once and attaches the in-memory bearer token", async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({ access_token: "fresh-token" }), { status: 200 }))
      .mockResolvedValueOnce(new Response(JSON.stringify([{ id: "resume-1", status: "parsed" }]), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    const result = await apiRequest<Array<{ id: string; status: string }>>("/resumes");
    expect(result[0].id).toBe("resume-1");
    expect(getAccessToken()).toBe("fresh-token");
    expect(fetchMock.mock.calls[1][1]).toMatchObject({
      credentials: "include",
      headers: expect.any(Headers),
    });
    const headers = fetchMock.mock.calls[1][1]?.headers as Headers;
    expect(headers.get("Authorization")).toBe("Bearer fresh-token");
  });

  it("normalizes backend errors without exposing unstructured response bodies", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(
      new Response(JSON.stringify({ error: { code: "not_found", message: "Resume not found", request_id: "req-7" } }), { status: 404 }),
    ));
    await expect(apiRequest("/resumes/missing", { authenticated: false })).rejects.toMatchObject({
      name: "ApiError", status: 404, code: "not_found", requestId: "req-7", message: "Resume not found",
    });
  });

  it("shares one refresh request across concurrent API calls", async () => {
    let resolveRefresh: (response: Response) => void = () => undefined;
    const refreshResponse = new Promise<Response>((resolve) => { resolveRefresh = resolve; });
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/auth/refresh")) return refreshResponse;
      return new Response(JSON.stringify(url.endsWith("/resumes") ? [] : { items: [], total: 0, limit: 20, offset: 0 }), { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);
    const first = apiRequest<unknown>("/resumes");
    const second = apiRequest<unknown>("/jobs");
    await Promise.resolve();
    expect(fetchMock.mock.calls.filter(([input]) => String(input).endsWith("/auth/refresh"))).toHaveLength(1);
    resolveRefresh(new Response(JSON.stringify({ access_token: "shared-token" }), { status: 200 }));
    await Promise.all([first, second]);
    expect(fetchMock.mock.calls.filter(([input]) => String(input).endsWith("/auth/refresh"))).toHaveLength(1);
  });

  it("downloads a PDF with the authenticated request and server filename", async () => {
    setAccessToken("download-token");
    vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(
      new Response(new Blob(["%PDF-1.7 resume text"], { type: "application/pdf" }), {
        status: 200,
        headers: {
          "Content-Disposition": 'attachment; filename="resume-ab12-r4.pdf"',
          "Content-Type": "application/pdf",
        },
      }),
    ));
    const downloaded = await apiDownload("/cowork/sessions/session-1/export", {
      method: "POST",
      body: { version_id: "version-4" },
    });
    expect(downloaded.filename).toBe("resume-ab12-r4.pdf");
    expect(downloaded.blob.type).toBe("application/pdf");
    expect(downloaded.blob.size).toBeGreaterThan(0);
    const [, request] = (fetch as ReturnType<typeof vi.fn>).mock.calls[0] as [string, RequestInit];
    expect((request.headers as Headers).get("Authorization")).toBe("Bearer download-token");
    expect(request.body).toBe(JSON.stringify({ version_id: "version-4" }));
  });

  it("keeps stale-export conflicts in the centralized API error shape", async () => {
    setAccessToken("download-token");
    vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(
      new Response(JSON.stringify({ error: { code: "conflict", message: "Resume version is stale" } }), { status: 409 }),
    ));
    await expect(apiDownload("/cowork/export", { method: "POST", body: { version_id: "old" } }))
      .rejects.toMatchObject({ name: "ApiError", status: 409, code: "conflict" });
  });
});
