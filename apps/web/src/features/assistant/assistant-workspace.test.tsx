import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, apiRequest, apiStream } from "@/lib/api/client";
import { AssistantWorkspace } from "./assistant-workspace";
import type { AssistantStatus } from "./types";

vi.mock("@/lib/api/client", async (original) => ({
  ...(await original<typeof import("@/lib/api/client")>()),
  apiRequest: vi.fn(),
  apiStream: vi.fn(),
}));
const request = vi.mocked(apiRequest);
const stream = vi.mocked(apiStream);

const budget = {
  messages_used: 2, messages_limit: 20, messages_remaining: 18, tokens_used: 30000, tokens_limit: 150000,
  tokens_remaining: 120000, resets_at: "2026-12-07T00:00:00Z",
};
const status = (over: Partial<AssistantStatus> = {}): AssistantStatus => ({
  available: true, reason: null, model: "claude-sonnet-5-5",
  consent: { active: false, granted_at: null, scope: "send_personal_context_to_anthropic", description: "Lets the assistant read your gap report and roadmap." },
  budget, notice: "Your messages are processed by Anthropic's Claude.", ...over,
});

function sse(...events: Array<[string, unknown]>): Response {
  const body = events.map(([name, data]) => `event: ${name}\ndata: ${JSON.stringify(data)}\n\n`).join("");
  return new Response(body, { headers: { "content-type": "text/event-stream" } });
}

function api(opts: { status?: AssistantStatus; later?: AssistantStatus; sessions?: unknown[] } = {}) {
  const calls: Array<[string, string | undefined]> = [];
  let statusReads = 0;
  let consent = opts.status?.consent.active ?? false;
  request.mockImplementation(async (path: string, options?: { method?: string }) => {
    calls.push([path, options?.method]);
    if (path === "/assistant/consent") {
      consent = options?.method === "PUT";
      return {};
    }
    if (path === "/assistant/status") {
      const base = statusReads++ === 0 || !opts.later ? (opts.status ?? status()) : opts.later;
      return { ...base, consent: { ...base.consent, active: consent } };
    }
    if (path === "/assistant/sessions" && options?.method === "POST") return { id: "s1", created_at: "", updated_at: "", preview: null };
    if (path === "/assistant/sessions") return opts.sessions ?? [];
    if (path.startsWith("/assistant/sessions/")) return { id: "s1", created_at: "", updated_at: "", preview: "q", messages: [] };
    throw new Error(`unexpected ${path}`);
  });
  return calls;
}

async function ask(text: string) {
  fireEvent.change(await screen.findByLabelText("Ask a question"), { target: { value: text } });
  fireEvent.click(screen.getByRole("button", { name: /Send/ }));
}

beforeEach(() => {
  request.mockReset();
  stream.mockReset();
});
afterEach(() => cleanup());

describe("AssistantWorkspace", () => {
  it("streams a verified answer with clickable citations and updates the budget", async () => {
    api({ later: status({ budget: { ...budget, messages_remaining: 17, tokens_remaining: 118000 } }) });
    stream.mockResolvedValue(
      sse(
        ["message", { user_message_id: "u1", assistant_message_id: "a1" }],
        ["tool", { name: "get_skill_demand", status: "ok" }],
        ["delta", { text: "Python appears in 23.5% of postings. " }],
        ["delta", { text: "Roadmaps order skills by prerequisites [1]." }],
        ["done", {
          message_id: "a1", withheld: 0, used_personal_context: false, tools: [],
          citations: [{ n: 1, source_type: "platform_doc", title: "How learning roadmaps work", url: null, excerpt: "A roadmap turns a gap report into an ordered plan." }],
          budget: { ...budget, messages_remaining: 17, tokens_remaining: 118000 },
        }],
      ),
    );
    render(<AssistantWorkspace />);
    await ask("How in demand is Python?");

    expect(await screen.findByText(/Python appears in 23.5% of postings/)).toBeTruthy();
    expect(screen.getByText("Checked demand data")).toBeTruthy();
    const link = await screen.findByRole("link", { name: "Source 1" });
    expect(link.getAttribute("href")).toBe("#source-a1-1");
    const sources = screen.getByRole("region", { name: "Sources" });
    expect(within(sources).getByText("How learning roadmaps work")).toBeTruthy();
    expect(within(sources).getByText("Help page")).toBeTruthy();
    await waitFor(() => expect(screen.getByText(/17 of 20/)).toBeTruthy());
    expect(stream.mock.calls[0]?.[0]).toBe("/assistant/sessions/s1/messages");
    expect(stream.mock.calls[0]?.[1]).toEqual({ content: "How in demand is Python?" });
  });

  it("never renders model text as HTML", async () => {
    api();
    stream.mockResolvedValue(
      sse(
        ["message", { user_message_id: "u1", assistant_message_id: "a1" }],
        ["delta", { text: "<img src=x onerror=alert(1)> and <b>bold</b>" }],
        ["done", { message_id: "a1", withheld: 0, used_personal_context: false, tools: [], citations: [], budget }],
      ),
    );
    const { container } = render(<AssistantWorkspace />);
    await ask("hello");
    expect(await screen.findByText(/<img src=x onerror=alert\(1\)>/)).toBeTruthy();
    expect(container.querySelector("img")).toBeNull();
    expect(container.querySelector("b")).toBeNull();
  });

  it("tells the student when statements were withheld", async () => {
    api();
    stream.mockResolvedValue(
      sse(
        ["message", { user_message_id: "u1", assistant_message_id: "a1" }],
        ["delta", { text: "Learn SQL first." }],
        ["done", { message_id: "a1", withheld: 2, used_personal_context: true, tools: [], citations: [], budget }],
      ),
    );
    render(<AssistantWorkspace />);
    await ask("what next?");
    expect(await screen.findByText(/2 statements were removed because they could not be verified/)).toBeTruthy();
    expect(screen.getByText(/used your gap report or roadmap/)).toBeTruthy();
  });

  it("explains an unavailable assistant and does not allow asking", async () => {
    api({ status: status({ available: false, reason: "not_configured", model: null }) });
    render(<AssistantWorkspace />);
    expect(await screen.findByText(/not available because it is not configured/)).toBeTruthy();
    expect((screen.getByLabelText("Ask a question") as HTMLTextAreaElement).disabled).toBe(true);
    expect(stream).not.toHaveBeenCalled();
  });

  it("blocks asking when today's allowance is used and says when it resets", async () => {
    api({ status: status({ budget: { ...budget, messages_remaining: 0, messages_used: 20 } }) });
    render(<AssistantWorkspace />);
    expect(await screen.findByText(/You have used today's messages\. It resets at/)).toBeTruthy();
    expect((screen.getByLabelText("Ask a question") as HTMLTextAreaElement).disabled).toBe(true);
  });

  it("shows a server budget refusal in the conversation", async () => {
    api();
    stream.mockRejectedValue(
      new ApiError(429, { error: { code: "assistant_budget_exceeded", message: "You have used today's message allowance.", details: { resets_at: "2026-12-07T00:00:00Z" } } }),
    );
    render(<AssistantWorkspace />);
    await ask("one more");
    expect(await screen.findByRole("alert")).toBeTruthy();
    expect(screen.getByText(/today's message allowance\. Your allowance resets at/)).toBeTruthy();
  });

  it("grants and withdraws consent with explicit buttons", async () => {
    const calls = api();
    render(<AssistantWorkspace />);
    expect(await screen.findByText("Not shared")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /Allow the assistant to use my gaps and roadmap/ }));
    await waitFor(() => expect(calls).toContainEqual(["/assistant/consent", "PUT"]));
    expect(await screen.findByText("Sharing allowed")).toBeTruthy();
    fireEvent.click(await screen.findByRole("button", { name: "Withdraw consent" }));
    await waitFor(() => expect(calls).toContainEqual(["/assistant/consent", "DELETE"]));
    expect(await screen.findByText(/Consent withdrawn/)).toBeTruthy();
    expect(await screen.findByText("Not shared")).toBeTruthy();
  });

  it("lets the student stop a reply", async () => {
    api();
    stream.mockImplementation(
      (_path: string, _body: unknown, signal?: AbortSignal) =>
        new Promise<Response>((_resolve, reject) => {
          signal?.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError")));
        }),
    );
    render(<AssistantWorkspace />);
    await ask("slow question");
    fireEvent.click(await screen.findByRole("button", { name: /Stop/ }));
    expect(await screen.findByText("You stopped this reply.")).toBeTruthy();
    expect(screen.getByRole("button", { name: /Send/ })).toBeTruthy();
  });

  it("deletes a conversation only after a second, explicit click", async () => {
    const calls = api({ sessions: [{ id: "s1", created_at: "", updated_at: "", preview: "First question" }] });
    render(<AssistantWorkspace />);
    fireEvent.click(await screen.findByRole("button", { name: /Delete conversation/ }));
    expect(calls.some(([p, m]) => p === "/assistant/sessions/s1" && m === "DELETE")).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: "Delete this conversation" }));
    await waitFor(() => expect(calls).toContainEqual(["/assistant/sessions/s1", "DELETE"]));
  });

  it("gives each allowance meter a valid accessible name", async () => {
    api();
    render(<AssistantWorkspace />);
    const meters = await screen.findAllByRole("progressbar");
    expect(meters.map((m) => m.getAttribute("aria-valuenow"))).toEqual(["18", "120000"]);
    for (const meter of meters) {
      const id = meter.getAttribute("aria-labelledby") ?? "";
      expect(id).not.toMatch(/\s/); // an id with a space is two ids to a screen reader
      expect(document.getElementById(id)?.textContent).toMatch(/left/);
    }
    expect(screen.getByRole("progressbar", { name: "Messages left" })).toBeTruthy();
  });

  it("limits question length and keeps Send disabled for empty text", async () => {
    api();
    render(<AssistantWorkspace />);
    const send = await screen.findByRole("button", { name: /Send/ });
    expect((send as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(screen.getByLabelText("Ask a question"), { target: { value: "x".repeat(2001) } });
    expect((screen.getByRole("button", { name: /Send/ }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByText(/2001\/2000 characters/)).toBeTruthy();
  });
});
