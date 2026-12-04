import { render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { setAccessToken } from "@/lib/api/client";
import { CoworkSetup } from "./cowork-setup";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
}));

afterEach(() => {
  setAccessToken(null);
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
});

describe("Cowork setup", () => {
  it("shows one correctly labelled upload control when jobs exist but no resume is saved", async () => {
    const fetchMock = vi.fn<typeof fetch>(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/auth/refresh")) {
        return new Response(JSON.stringify({ access_token: "setup-token" }), { status: 200 });
      }
      if (url.endsWith("/resumes")) return new Response("[]", { status: 200 });
      if (url.includes("/jobs?")) {
        return new Response(JSON.stringify({
          items: [{ id: 7, title: "Data Engineer", company: "Example" }],
          total: 1,
          limit: 100,
          offset: 0,
        }), { status: 200 });
      }
      return new Response(JSON.stringify({ error: { message: "Unexpected request" } }), { status: 404 });
    });
    vi.stubGlobal("fetch", fetchMock);

    render(<CoworkSetup />);

    expect(await screen.findByLabelText("Upload a resume")).toBeInTheDocument();
    expect(document.querySelectorAll("#resume-file")).toHaveLength(1);
    expect(screen.getByLabelText("Resume")).toBeInTheDocument();
    expect(screen.getByLabelText("Select a job")).toBeInTheDocument();
  });

  it("includes synthetic job postings only in an explicitly configured E2E build", async () => {
    vi.stubEnv("NEXT_PUBLIC_INCLUDE_SYNTHETIC_JOBS", "true");
    const fetchMock = vi.fn<typeof fetch>(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/auth/refresh")) return new Response(JSON.stringify({ access_token: "setup-token" }), { status: 200 });
      if (url.endsWith("/resumes")) return new Response("[]", { status: 200 });
      if (url.includes("/jobs?")) return new Response(JSON.stringify({ items: [], total: 0, limit: 100, offset: 0 }), { status: 200 });
      return new Response(JSON.stringify({ error: { message: "Unexpected request" } }), { status: 404 });
    });
    vi.stubGlobal("fetch", fetchMock);

    render(<CoworkSetup />);

    await screen.findByLabelText("Select a job");
    await waitFor(() => {
      expect(fetchMock.mock.calls.some(([input]) => String(input).includes("include_synthetic=true"))).toBe(true);
    });
  });
});
