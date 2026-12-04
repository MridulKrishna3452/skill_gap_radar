import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { AuthProvider } from "@/features/auth/auth-provider";
import { ProtectedRoute } from "@/features/auth/protected-route";
import { CoworkWorkspace } from "./cowork-workspace";

vi.mock("next/navigation", () => ({
  useParams: () => ({ sessionId: "session-1" }),
  usePathname: () => "/cowork/session-1",
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
}));

describe("Cowork workspace", () => {
  it("loads and renders owner-scoped comparison data after authentication", async () => {
    const user = userEvent.setup();
    const session = {
      id: "session-1", resume_id: "resume-1", job_posting_id: 9,
      job: { title: "Data Engineer", company: "Example Labs" }, status: "succeeded", error_code: null,
      ai_status: "idle", ai_error_code: null, anthropic_consent: false,
      consent_policy_version: "cowork-consent-v1",
      current_version: { id: "version-1", revision: 1, text: "Built Python pipelines", text_hash: "hash", change_summary: "Original" },
      match_score: { score: 75, reason: null, requirements_evaluated: 3, supported_count: 1, related_count: 1, missing_count: 1, formula: "weighted" },
      requirements: [
        { id: "req-1", key: "skill:4", label: "Python", importance: "required", importance_weight: 1, fit: "supported", source_field: "description", source_excerpt: "Python required", source_start: 0, source_end: 15, source_hash: "hash", extractor_version: "test", explanation: "The parsed resume directly demonstrates Python. The anchored resume evidence is shown below.", eligible_for_score: true, resume_evidence: [{ version_id: "version-1", start: 6, end: 12, quote: "Python", anchor_hash: "hash", color: "green", page_refs: [] }] },
        { id: "req-2", key: "skill:5", label: "SQL", importance: "nice_to_have", importance_weight: 0.4, fit: "related", source_field: "description", source_excerpt: "SQL experience", source_start: 16, source_end: 31, source_hash: "hash2", extractor_version: "test", explanation: "The resume contains related evidence for SQL, but it does not directly establish this exact requirement.", eligible_for_score: true, resume_evidence: [{ version_id: "version-1", start: 6, end: 12, quote: "Python", anchor_hash: "hash", color: "yellow", page_refs: [] }] },
        { id: "req-3", key: "skill:6", label: "Go", importance: "required", importance_weight: 1, fit: "missing", source_field: "description", source_excerpt: "Go required", source_start: 32, source_end: 43, source_hash: "hash3", extractor_version: "test", explanation: "No sufficient evidence for Go was found in the parsed resume. This does not establish that the candidate lacks the skill.", eligible_for_score: true, resume_evidence: [] },
      ],
      annotations: [{ id: "annotation-1", version_id: "version-1", requirement_id: "req-1", color: "green", start: 6, end: 12, quote: "Python", anchor_hash: "hash", reason: "Direct resume evidence.", evidence_strength: "strong", page_refs: [] }],
      suggestions: [], created_at: "2026-12-02T00:00:00Z", updated_at: "2026-12-02T00:00:00Z",
    };
    const fetchMock = vi.fn<typeof fetch>(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith("/auth/refresh")) return new Response(JSON.stringify({ access_token: "session-token" }), { status: 200 });
      if (url.endsWith("/me")) return new Response(JSON.stringify({ id: "user-1", email: "student@example.invalid", role: "student", is_active: true }), { status: 200 });
      if (url.endsWith("/cowork/sessions/session-1/versions")) return new Response(JSON.stringify([session.current_version]), { status: 200 });
      if (url.endsWith("/cowork/sessions/session-1")) return new Response(JSON.stringify(session), { status: 200 });
      if (url.endsWith("/cowork/sessions/session-1/export")) {
        expect(init?.method).toBe("POST");
        expect(JSON.parse(String(init?.body))).toEqual({ version_id: "version-1" });
        return new Response(new Blob(["%PDF-1.7 Built Python pipelines"], { type: "application/pdf" }), {
          status: 200,
          headers: { "Content-Disposition": 'attachment; filename="resume-session-r1.pdf"' },
        });
      }
      return new Response(JSON.stringify({ error: { message: "Unexpected request" } }), { status: 404 });
    });
    vi.stubGlobal("fetch", fetchMock);
    const createObjectURL = vi.fn(() => "blob:resume-pdf");
    Object.defineProperty(URL, "createObjectURL", { configurable: true, value: createObjectURL });
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => undefined);

    render(<AuthProvider><ProtectedRoute><CoworkWorkspace /></ProtectedRoute></AuthProvider>);
    expect(await screen.findByRole("link", { name: "Skip to main content" })).toHaveAttribute("href", "#main-content");
    expect(await screen.findByRole("heading", { name: "Data Engineer" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Overall resume match" })).toBeInTheDocument();
    expect(screen.getByText("75.0")).toBeInTheDocument();
    expect(screen.getByText("The parsed resume directly demonstrates Python. The anchored resume evidence is shown below.")).toBeInTheDocument();
    expect(screen.getByText("The resume contains related evidence for SQL, but it does not directly establish this exact requirement.")).toBeInTheDocument();
    expect(screen.getByText("No sufficient evidence for Go was found in the parsed resume. This does not establish that the candidate lacks the skill.")).toBeInTheDocument();
    expect(screen.getAllByText("Resume evidence")).toHaveLength(3);
    expect(screen.getByText(/Go required/)).toBeInTheDocument();
    expect(screen.getByText("Python", { selector: "p" })).toBeInTheDocument();
    const comparisonCall = fetchMock.mock.calls.find(([input]) => String(input).endsWith("/cowork/sessions/session-1"));
    await waitFor(() => expect(comparisonCall).toBeDefined());
    expect((comparisonCall?.[1]?.headers as Headers).get("Authorization")).toBe("Bearer session-token");
    await user.click(screen.getByRole("button", { name: "Export PDF" }));
    expect(await screen.findByRole("status")).toHaveTextContent("Exported revision 1 as a PDF.");
    expect(createObjectURL).toHaveBeenCalledOnce();
    expect(click).toHaveBeenCalledOnce();
  });

  it("shows why the score is unavailable without displaying a misleading zero", async () => {
    const session = {
      id: "session-1", resume_id: "resume-1", job_posting_id: 9,
      job: { title: "Data Engineer", company: "Example Labs" }, status: "succeeded", error_code: null,
      ai_status: "idle", ai_error_code: null, anthropic_consent: false,
      consent_policy_version: "cowork-consent-v1",
      current_version: { id: "version-1", revision: 1, text: "Synthetic resume", text_hash: "hash", change_summary: "Original" },
      match_score: { score: null, reason: "insufficient_requirements", requirements_evaluated: 2, supported_count: 1, related_count: 0, missing_count: 1, formula: "weighted" },
      requirements: [], annotations: [], suggestions: [],
      created_at: "2026-12-02T00:00:00Z", updated_at: "2026-12-02T00:00:00Z",
    };
    const fetchMock = vi.fn<typeof fetch>(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/auth/refresh")) return new Response(JSON.stringify({ access_token: "session-token" }), { status: 200 });
      if (url.endsWith("/me")) return new Response(JSON.stringify({ id: "user-1", email: "student@example.invalid", role: "student", is_active: true }), { status: 200 });
      if (url.endsWith("/cowork/sessions/session-1/versions")) return new Response(JSON.stringify([session.current_version]), { status: 200 });
      if (url.endsWith("/cowork/sessions/session-1")) return new Response(JSON.stringify(session), { status: 200 });
      return new Response(JSON.stringify({ error: { message: "Unexpected request" } }), { status: 404 });
    });
    vi.stubGlobal("fetch", fetchMock);
    render(<AuthProvider><ProtectedRoute><CoworkWorkspace /></ProtectedRoute></AuthProvider>);
    expect(await screen.findByText("A score is unavailable because fewer than three valid job requirements were found.")).toBeInTheDocument();
    expect(screen.queryByText("0.0")).not.toBeInTheDocument();
    expect(screen.getByText("2", { selector: "dd" })).toBeInTheDocument();
  });

  it("lets the user edit a pending suggestion and explicitly save it as a new version", async () => {
    const user = userEvent.setup();
    const session = {
      id: "session-1", resume_id: "resume-1", job_posting_id: 9,
      job: { title: "Data Engineer", company: "Example Labs" }, status: "succeeded", error_code: null,
      ai_status: "succeeded", ai_error_code: null, anthropic_consent: false,
      consent_policy_version: "cowork-consent-v1",
      current_version: { id: "version-1", revision: 1, text: "Built Python pipelines", text_hash: "hash", change_summary: "Original" },
      match_score: { score: 100, reason: null, requirements_evaluated: 3, supported_count: 3, related_count: 0, missing_count: 0, formula: "weighted" },
      requirements: [], annotations: [],
      suggestions: [{ id: "suggestion-1", base_version_id: "version-1", kind: "rewrite", start: 6, end: 12, original_text: "Python", anchor_hash: "hash", suggested_replacement: "Built Python pipelines", reason: "Clarifies supported work", evidence_strength: "strong", status: "pending", requirement: { id: "req-1", key: "python", label: "Python", importance: "required", fit: "supported", source_field: "description", source_excerpt: null, source_start: null, source_end: null, source_hash: "hash", extractor_version: "test" }, evidence: [] }],
      created_at: "2026-12-02T00:00:00Z", updated_at: "2026-12-02T00:00:00Z",
    };
    const fetchMock = vi.fn<typeof fetch>(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith("/auth/refresh")) return new Response(JSON.stringify({ access_token: "session-token" }), { status: 200 });
      if (url.endsWith("/me")) return new Response(JSON.stringify({ id: "user-1", email: "student@example.invalid", role: "student", is_active: true }), { status: 200 });
      if (url.endsWith("/cowork/sessions/session-1/versions")) return new Response(JSON.stringify([session.current_version]), { status: 200 });
      if (url.endsWith("/cowork/sessions/session-1")) return new Response(JSON.stringify(session), { status: 200 });
      if (url.endsWith("/suggestion-1")) {
        expect(init?.method).toBe("PATCH");
        expect(JSON.parse(String(init?.body))).toEqual({ expected_version_id: "version-1", suggested_replacement: "Built Python pipelines" });
        return new Response(JSON.stringify({ status: "edited", version: { ...session.current_version, id: "version-2", revision: 2 } }), { status: 200 });
      }
      return new Response(JSON.stringify({ error: { message: "Unexpected request" } }), { status: 404 });
    });
    vi.stubGlobal("fetch", fetchMock);
    render(<AuthProvider><ProtectedRoute><CoworkWorkspace /></ProtectedRoute></AuthProvider>);
    expect(await screen.findByRole("heading", { name: "Data Engineer" })).toBeInTheDocument();
    expect(await screen.findByText("Clarifies supported work")).toBeInTheDocument();
    const replacement = screen.getByRole("textbox", { name: /SUGGESTED WORDING/ });
    await user.clear(replacement);
    await user.type(replacement, "Built Python pipelines");
    await user.click(screen.getByRole("button", { name: "Save edit" }));
    expect(await screen.findByRole("status")).toHaveTextContent(/new immutable version/);
    expect(fetchMock.mock.calls.some(([input]) => String(input).endsWith("/suggestion-1"))).toBe(true);
  });

  it.each(["Accept", "Reject"] as const)("lets the user explicitly %s a suggestion", async (action) => {
    const user = userEvent.setup();
    const session = {
      id: "session-1", resume_id: "resume-1", job_posting_id: 9,
      job: { title: "Data Engineer", company: "Example Labs" }, status: "succeeded", error_code: null,
      ai_status: "succeeded", ai_error_code: null, anthropic_consent: false,
      consent_policy_version: "cowork-consent-v1",
      current_version: { id: "version-1", revision: 1, text: "Built Python pipelines", text_hash: "hash", change_summary: "Original", parent_version_id: null, actor_id: "user-1", created_at: "2026-12-02T00:00:00Z" },
      match_score: { score: 100, reason: null, requirements_evaluated: 3, supported_count: 3, related_count: 0, missing_count: 0, formula: "weighted" },
      requirements: [], annotations: [],
      suggestions: [{ id: "suggestion-1", base_version_id: "version-1", kind: "rewrite", start: 6, end: 12, original_text: "Python", anchor_hash: "hash", suggested_replacement: "Built Python pipelines", reason: "Clarifies supported work", evidence_strength: "strong", status: "pending", requirement: null, evidence: [] }],
      created_at: "2026-12-02T00:00:00Z", updated_at: "2026-12-02T00:00:00Z",
    };
    const endpoint = action.toLowerCase();
    const fetchMock = vi.fn<typeof fetch>(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith("/auth/refresh")) return new Response(JSON.stringify({ access_token: "session-token" }), { status: 200 });
      if (url.endsWith("/me")) return new Response(JSON.stringify({ id: "user-1", email: "student@example.invalid", role: "student", is_active: true }), { status: 200 });
      if (url.endsWith("/cowork/sessions/session-1/versions")) return new Response(JSON.stringify([session.current_version]), { status: 200 });
      if (url.endsWith("/cowork/sessions/session-1")) return new Response(JSON.stringify(session), { status: 200 });
      if (url.endsWith(`/suggestion-1/${endpoint}`)) {
        expect(init?.method).toBe("POST");
        expect(JSON.parse(String(init?.body))).toEqual({ expected_version_id: "version-1" });
        return new Response(JSON.stringify({ status: endpoint === "accept" ? "accepted" : "rejected", version: null }), { status: 200 });
      }
      return new Response(JSON.stringify({ error: { message: "Unexpected request" } }), { status: 404 });
    });
    vi.stubGlobal("fetch", fetchMock);
    render(<AuthProvider><ProtectedRoute><CoworkWorkspace /></ProtectedRoute></AuthProvider>);
    await user.click(await screen.findByRole("button", { name: action }));
    expect(await screen.findByRole("status")).toHaveTextContent(action === "Accept" ? /new immutable version/ : /text is unchanged/);
    expect(fetchMock.mock.calls.some(([input]) => String(input).endsWith(`/suggestion-1/${endpoint}`))).toBe(true);
  });
});
