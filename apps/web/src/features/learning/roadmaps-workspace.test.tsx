import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, apiRequest, type RequestOptions } from "@/lib/api/client";
import { RoadmapsWorkspace } from "./roadmaps-workspace";

vi.mock("@/lib/api/client", async (original) => ({
  ...(await original<typeof import("@/lib/api/client")>()),
  apiRequest: vi.fn(),
}));
const request = vi.mocked(apiRequest);

const role = { id: 1, slug: "backend-dev", name: "Backend Developer" };
const target = { type: "role", id: 1, slug: role.slug, name: role.name };
const gapSkill = {
  skill_id: 2, slug: "sql", name: "SQL", importance: "role_core", evidence_state: "no_recorded_evidence",
  evidence_sources: [], self_reported_proficiency: null, demand_share: null, demand_postings: null,
  gap_fraction: 1, priority_weight: 1, explanation: "No matching skill record was found.",
  core_skill_position: 0, reviewed_resource_count: 1,
};
const gap = {
  target, skills: [gapSkill], formula: "gap multiplied by role weight",
  demand_window: { postings: 4 }, low_sample: true, resume_id: null, cowork_session_id: null,
};
const resource = {
  id: 9, title: "Synthetic SQL guide", provider: "Test fixture", canonical_url: "https://learn.example.test/sql",
  resource_type: "tutorial", difficulty: "beginner", estimated_hours: "2.50", pricing_status: "unknown",
  cost_amount: null, currency: null, verified_at: "2026-12-01T00:00:00Z", recommendation_reason: "Reviewed",
};
const item = {
  id: "item-1", skill_id: 2, skill_slug: "sql", skill_name: "SQL", position: 0, importance: "role_core",
  evidence_state: "no_recorded_evidence", gap_fraction: 1, priority_weight: 1,
  priority_explanation: "No matching skill record was found.", learning_objective: "Build SQL evidence.",
  prerequisites: [], resources: [resource], editorial_guidance: null, estimated_hours: "2.50",
  status: "not_started", is_required: true, change: null, start_date: null, target_date: null, completed_at: null,
};
const summary = {
  id: "roadmap-1", parent_roadmap_id: null, target_type: "role", target, revision: 1, status: "active",
  is_stale: false, overall_progress: 0, total_items: 1, completed_items: 0, generated_at: "2026-12-05T00:00:00Z",
};
const roadmap = {
  ...summary, user_id: "user-1", resume_id: null, cowork_session_id: null, input_snapshot_hash: "hash",
  formula: gap.formula, changes: null,
  milestones: [{ id: "m1", position: 0, title: "Priority skills", objective: "Build SQL evidence.", estimated_hours: "2.50", target_date: null, progress: 0, completed_items: 0, total_items: 1, items: [item] }],
};

type Overrides = Partial<Record<string, (options?: RequestOptions) => unknown>>;

/** Fake API keyed by "METHOD path-prefix"; `overrides` replace single routes. */
function fakeApi({ existing = false, overrides = {} as Overrides } = {}) {
  request.mockImplementation(async (path: string, options?: RequestOptions) => {
    const method = options?.method ?? "GET";
    const key = `${method} ${path.split("?")[0]}`;
    if (overrides[key]) return overrides[key]!(options) as never;
    if (path === "/roles") return [role] as never;
    if (path.startsWith("/jobs")) return { items: [] } as never;
    if (key === "GET /me/roadmaps") return { items: existing ? [summary] : [] } as never;
    if (path.startsWith("/gaps/me")) return gap as never;
    if (path.startsWith("/me/skill-development") || path.endsWith("/progress")) return { items: [] } as never;
    return roadmap as never;
  });
}

const called = (path: string, method: string) =>
  request.mock.calls.filter(([url, options]) => url === path && options?.method === method);

describe("RoadmapsWorkspace", () => {
  beforeEach(() => {
    request.mockReset();
    // jsdom does not implement modal dialogs.
    HTMLDialogElement.prototype.showModal = function showModal() { this.open = true; };
  });
  afterEach(cleanup);

  it("shows loading, then the empty state", async () => {
    fakeApi();
    render(<RoadmapsWorkspace />);
    expect(screen.getByRole("status")).toHaveTextContent("Loading");
    expect(await screen.findByText("No roadmap yet")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Build my roadmap/ })).toBeDisabled();
  });

  it("explains gaps and low-confidence demand for the chosen target", async () => {
    fakeApi();
    render(<RoadmapsWorkspace />);
    fireEvent.change(await screen.findByRole("combobox", { name: "Target role or job" }), { target: { value: "role:backend-dev" } });
    fireEvent.click(screen.getByRole("button", { name: "Gap analysis" }));
    expect(await screen.findByText("Skills for Backend Developer")).toBeInTheDocument();
    expect(screen.getByText(/Low confidence/)).toBeInTheDocument();
    expect(screen.getByText("Not enough data")).toBeInTheDocument();
    expect(screen.getByText("No matching skill record was found.")).toBeInTheDocument();
    expect(screen.getByText(/does not mean you do not know them/)).toBeInTheDocument();
  });

  it("refuses to build a plan when the target has no data", async () => {
    fakeApi({ overrides: { "GET /gaps/me": () => ({ ...gap, skills: [] }) } });
    render(<RoadmapsWorkspace />);
    fireEvent.change(await screen.findByRole("combobox", { name: "Target role or job" }), { target: { value: "role:backend-dev" } });
    expect(await screen.findByText(/not enough data to plan this target/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Build my roadmap/ })).toBeDisabled();
  });

  it("generates a roadmap with a retry-safe request key", async () => {
    fakeApi();
    render(<RoadmapsWorkspace />);
    fireEvent.change(await screen.findByRole("combobox", { name: "Target role or job" }), { target: { value: "role:backend-dev" } });
    const build = screen.getByRole("button", { name: /Build my roadmap/ });
    await waitFor(() => expect(build).toBeEnabled());
    fireEvent.click(build);
    expect(await screen.findByText("Priority skills")).toBeInTheDocument();
    expect(called("/me/roadmaps", "POST")[0][1]?.body).toEqual({ role_slug: "backend-dev", request_key: expect.any(String) });
  });

  it("renders an existing roadmap with resources that open safely", async () => {
    fakeApi({ existing: true });
    render(<RoadmapsWorkspace />);
    expect(await screen.findByText("Priority skills")).toBeInTheDocument();
    const link = screen.getByRole("link", { name: /Synthetic SQL guide/ });
    expect(link).toHaveAttribute("href", resource.canonical_url);
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
    expect(screen.getByText(/Price not verified/)).toBeInTheDocument();
    expect(screen.getByRole("progressbar", { name: "Overall roadmap progress" })).toBeInTheDocument();
  });

  it("says so when no verified resource exists and never makes a non-HTTPS link", async () => {
    const bare = { ...item, id: "item-2", skill_name: "Git", resources: [] };
    const unsafe = { ...item, resources: [{ ...resource, canonical_url: "javascript:alert(1)" }] };
    const detail = { ...roadmap, milestones: [{ ...roadmap.milestones[0], items: [unsafe, bare] }] };
    fakeApi({ existing: true, overrides: { "GET /me/roadmaps/roadmap-1": () => detail } });
    render(<RoadmapsWorkspace />);
    expect(await screen.findByText(/No verified resource is currently available/)).toBeInTheDocument();
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
  });

  it("asks before recording completion and reports success", async () => {
    fakeApi({ existing: true });
    render(<RoadmapsWorkspace />);
    const select = await screen.findByRole("combobox", { name: "Progress for SQL" });
    fireEvent.change(select, { target: { value: "completed" } });
    const dialog = screen.getByRole("dialog", { name: "Record learning progress?" });
    expect(called("/roadmap-items/item-1", "PATCH")).toHaveLength(0);
    fireEvent.click(within(dialog).getByRole("button", { name: "Confirm completion" }));
    expect(await screen.findByText("SQL marked completed.")).toBeInTheDocument();
    expect(called("/roadmap-items/item-1", "PATCH")[0][1]?.body).toMatchObject({ status: "completed" });
  });

  it("blocks reversed dates and saves valid ones", async () => {
    fakeApi({ existing: true });
    render(<RoadmapsWorkspace />);
    const start = await screen.findByLabelText("Start date for SQL");
    const due = screen.getByLabelText("Target date for SQL");
    fireEvent.change(start, { target: { value: "2027-02-10" } });
    fireEvent.change(due, { target: { value: "2027-02-01" } });
    expect(screen.getByRole("alert")).toHaveTextContent("Start date must not be after");
    expect(screen.getByRole("button", { name: "Save dates for SQL" })).toBeDisabled();
    fireEvent.change(due, { target: { value: "2027-02-20" } });
    fireEvent.click(screen.getByRole("button", { name: "Save dates for SQL" }));
    await waitFor(() => expect(called("/roadmap-items/item-1", "PATCH")[0][1]?.body).toMatchObject({ start_date: "2027-02-10", target_date: "2027-02-20" }));
  });

  it("confirms recalculation and summarises what changed", async () => {
    const revised = {
      ...roadmap, id: "roadmap-2", revision: 2,
      changes: { new_items: ["Git"], existing_items: [], completed_items: ["SQL"], no_longer_required: [], newly_supported: ["SQL"], newly_missing: [] },
    };
    fakeApi({ existing: true, overrides: { "POST /me/roadmaps/roadmap-1/recalculate": () => revised } });
    render(<RoadmapsWorkspace />);
    fireEvent.click(await screen.findByRole("button", { name: "Recalculate" }));
    fireEvent.click(screen.getByRole("button", { name: "Create new revision" }));
    const changes = await screen.findByRole("region", { name: "What changed in this revision" });
    expect(changes).toHaveTextContent("Now supported by evidence: SQL");
    expect(changes).toHaveTextContent("Completed work kept: SQL");
    expect(screen.getByText(/Revision 2 created/)).toBeInTheDocument();
  });

  it("shows evidence history separately from learning progress", async () => {
    fakeApi({
      existing: true,
      overrides: {
        "GET /me/skill-development": () => ({ items: [{ id: "e1", skill_id: 2, skill_name: "SQL", source_type: "resume", evidence_state: "resume_supported", previous_state: "self_declared", proficiency_snapshot: null, previous_proficiency_snapshot: null, observed_at: "2026-12-05T00:00:00Z" }] }),
      },
    });
    render(<RoadmapsWorkspace />);
    fireEvent.click(await screen.findByRole("button", { name: "History" }));
    expect(screen.getByText("SQL: Self-declared → Mentioned in resume")).toBeInTheDocument();
    expect(screen.getByText("No progress recorded yet.")).toBeInTheDocument();
  });

  it("shows the API's message when saving fails", async () => {
    fakeApi({
      existing: true,
      overrides: { "PATCH /roadmap-items/item-1": () => { throw new ApiError(409, { error: { message: "Only the active roadmap can be updated" } }); } },
    });
    render(<RoadmapsWorkspace />);
    fireEvent.change(await screen.findByRole("combobox", { name: "Progress for SQL" }), { target: { value: "in_progress" } });
    expect(await screen.findByRole("alert")).toHaveTextContent("Only the active roadmap can be updated");
  });

  it("offers a retry when loading fails", async () => {
    request.mockRejectedValue(new Error("offline"));
    render(<RoadmapsWorkspace />);
    expect(await screen.findByRole("alert")).toHaveTextContent("could not be");
    expect(screen.getByRole("button", { name: "Retry" })).toBeInTheDocument();
  });
});
