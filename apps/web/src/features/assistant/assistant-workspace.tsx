"use client";

import { useCallback, useEffect, useId, useRef, useState, type KeyboardEvent } from "react";
import { LoaderCircle, MessageSquarePlus, Send, Square, Trash2 } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { ApiError, apiRequest, apiStream } from "@/lib/api/client";
import { MessageView } from "./message-view";
import { readSse } from "./sse";
import type { AssistantStatus, Budget, ChatMessage, DoneEvent, SessionDetail, SessionSummary } from "./types";

const MAX_QUESTION = 2000;
const MIN_TOKENS_TO_ASK = 2000;
const EXAMPLES = [
  "Which skills are most in demand for backend developers?",
  "Is there a forecast for Python demand?",
  "How does the job match score work?",
];

function describe(error: unknown, fallback: string): string {
  return error instanceof ApiError ? error.message : fallback;
}

function resetTime(iso: string): string {
  return new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

let counter = 0;
const localId = (prefix: string) => `${prefix}-${++counter}`;

function patchLast(messages: ChatMessage[], change: (m: ChatMessage) => ChatMessage): ChatMessage[] {
  const next = messages.slice();
  const last = next.length - 1;
  if (last >= 0) next[last] = change(next[last]);
  return next;
}

function budgetBlocked(budget: Budget): string | null {
  if (budget.messages_remaining <= 0) return "You have used today's messages.";
  if (budget.tokens_remaining < MIN_TOKENS_TO_ASK) return "You have used today's token allowance.";
  return null;
}

export function AssistantWorkspace() {
  const [status, setStatus] = useState<AssistantStatus | null>(null);
  const [sessions, setSessions] = useState<SessionSummary[]>([]);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [draft, setDraft] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [sending, setSending] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [consentBusy, setConsentBusy] = useState(false);
  const abort = useRef<AbortController | null>(null);
  const logEnd = useRef<HTMLDivElement | null>(null);

  const refresh = useCallback(async () => {
    const [nextStatus, nextSessions] = await Promise.all([
      apiRequest<AssistantStatus>("/assistant/status"),
      apiRequest<SessionSummary[]>("/assistant/sessions"),
    ]);
    setStatus(nextStatus);
    setSessions(nextSessions);
    return nextSessions;
  }, []);

  const openSession = useCallback(async (id: string) => {
    setError("");
    try {
      const detail = await apiRequest<SessionDetail>(`/assistant/sessions/${id}`);
      setActiveId(id);
      setMessages(detail.messages);
      setConfirmDelete(false);
    } catch (err) {
      setError(describe(err, "This conversation could not be opened."));
    }
  }, []);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      refresh()
        .then((list) => (list[0] ? openSession(list[0].id) : undefined))
        .catch((err: unknown) => setError(describe(err, "The assistant could not be loaded.")))
        .finally(() => setLoading(false));
    }, 0);
    return () => window.clearTimeout(timer);
  }, [refresh, openSession]);

  useEffect(() => {
    logEnd.current?.scrollIntoView?.({ block: "end" });
  }, [messages]);

  useEffect(() => () => abort.current?.abort(), []);

  async function toggleConsent(grant: boolean) {
    setConsentBusy(true);
    setError("");
    try {
      await apiRequest("/assistant/consent", { method: grant ? "PUT" : "DELETE" });
      setNotice(
        grant
          ? "The assistant can now use your gap report and roadmap."
          : "Consent withdrawn. The assistant no longer uses your personal data.",
      );
      await refresh();
    } catch (err) {
      setError(describe(err, "Your consent choice could not be saved."));
    } finally {
      setConsentBusy(false);
    }
  }

  function newConversation() {
    setActiveId(null);
    setMessages([]);
    setNotice("");
    setError("");
    setConfirmDelete(false);
  }

  async function removeConversation() {
    if (!activeId) return;
    try {
      await apiRequest(`/assistant/sessions/${activeId}`, { method: "DELETE" });
      setNotice("Conversation deleted.");
      const list = await refresh();
      setActiveId(null);
      setMessages([]);
      setConfirmDelete(false);
      if (list[0]) await openSession(list[0].id);
    } catch (err) {
      setError(describe(err, "The conversation could not be deleted."));
    }
  }

  async function send(text: string) {
    const question = text.trim();
    if (!question || sending) return;
    setError("");
    setNotice("");
    setSending(true);
    const controller = new AbortController();
    abort.current = controller;
    const userMessage: ChatMessage = {
      id: localId("user"), role: "user", content: question, status: "complete",
      citations: [], withheld_sentences: 0, used_personal_context: false, created_at: new Date().toISOString(),
    };
    const replyMessage: ChatMessage = {
      id: localId("reply"), role: "assistant", content: "", status: "streaming",
      citations: [], withheld_sentences: 0, used_personal_context: false, created_at: new Date().toISOString(), tools: [],
    };
    setMessages((current) => [...current, userMessage, replyMessage]);
    setDraft("");
    try {
      let sessionId = activeId;
      if (!sessionId) {
        const created = await apiRequest<SessionSummary>("/assistant/sessions", { method: "POST" });
        sessionId = created.id;
        setActiveId(created.id);
      }
      const response = await apiStream(`/assistant/sessions/${sessionId}/messages`, { content: question }, controller.signal);
      for await (const { event, data } of readSse(response)) {
        if (event === "message") {
          const ids = data as { user_message_id: string; assistant_message_id: string };
          setMessages((current) =>
            current.map((m) =>
              m.id === userMessage.id ? { ...m, id: ids.user_message_id }
              : m.id === replyMessage.id ? { ...m, id: ids.assistant_message_id } : m),
          );
          replyMessage.id = ids.assistant_message_id;
        } else if (event === "delta") {
          const { text: piece } = data as { text: string };
          setMessages((current) => patchLast(current, (m) => ({ ...m, content: m.content + piece })));
        } else if (event === "tool") {
          const { name } = data as { name: string };
          setMessages((current) => patchLast(current, (m) => ({ ...m, tools: [...(m.tools ?? []), name] })));
        } else if (event === "done") {
          const done = data as DoneEvent;
          setMessages((current) =>
            patchLast(current, (m) => ({
              ...m, status: "complete", citations: done.citations, withheld_sentences: done.withheld,
              used_personal_context: done.used_personal_context,
            })),
          );
          setStatus((current) => (current ? { ...current, budget: done.budget } : current));
        } else if (event === "error") {
          const failure = data as { message?: string };
          setMessages((current) =>
            patchLast(current, (m) => ({ ...m, status: "error", error_text: failure.message })),
          );
        }
      }
    } catch (err) {
      if (controller.signal.aborted) {
        setMessages((current) => patchLast(current, (m) => ({ ...m, status: "cancelled" })));
      } else {
        let text = describe(err, "The assistant could not answer. Please try again.");
        if (err instanceof ApiError && err.code === "assistant_budget_exceeded") {
          text = `${err.message} Your allowance resets at ${resetTimeFrom(err)}.`;
        }
        setMessages((current) => patchLast(current, (m) => ({ ...m, status: "error", error_text: text })));
      }
    } finally {
      setSending(false);
      abort.current = null;
      void refresh().catch(() => undefined);
    }
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      void send(draft);
    }
  }

  if (loading) {
    return (
      <p className="flex items-center gap-2 text-sm text-muted" role="status">
        <LoaderCircle className="size-4 animate-spin" aria-hidden="true" /> Loading the assistant…
      </p>
    );
  }

  const blocked = status ? budgetBlocked(status.budget) : null;
  const unavailable = status ? !status.available : false;
  const cannotAsk = unavailable || Boolean(blocked) || sending;
  const tooLong = draft.length > MAX_QUESTION;

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-3xl font-semibold tracking-tight">Career assistant</h1>
        <p className="mt-2 max-w-3xl text-sm leading-6 text-muted">
          Ask about skills, demand, forecasts, courses and your own plan. Numbers come from live lookups, and every
          claim from a document links to its source.
        </p>
      </div>
      {error ? <p role="alert" className="rounded-md bg-red-soft p-3 text-sm text-red-ink">{error}</p> : null}
      {notice ? <p role="status" className="rounded-md bg-green-soft p-3 text-sm text-green-ink">{notice}</p> : null}
      {unavailable ? (
        <p role="status" className="rounded-md bg-yellow-soft p-3 text-sm text-yellow-ink">
          The assistant is not available because it is not configured on this server. Nothing is guessed in its place.
          Ask an administrator to add an Anthropic API key.
        </p>
      ) : null}

      <div className="grid grid-cols-[minmax(0,1fr)] gap-6 lg:grid-cols-[20rem_minmax(0,1fr)]">
        <div className="order-2 min-w-0 space-y-4 lg:order-1">
          {status ? (
            <Card>
              <CardHeader><h2 className="text-base font-semibold">Your personal data</h2></CardHeader>
              <CardContent className="space-y-3 text-sm">
                <p className="leading-6 text-muted">{status.consent.description}</p>
                <p>
                  Status:{" "}
                  <Badge tone={status.consent.active ? "green" : "neutral"}>
                    {status.consent.active ? "Sharing allowed" : "Not shared"}
                  </Badge>
                </p>
                {status.consent.active ? (
                  <Button variant="secondary" disabled={consentBusy} onClick={() => void toggleConsent(false)}>
                    Withdraw consent
                  </Button>
                ) : (
                  <Button disabled={consentBusy || unavailable} onClick={() => void toggleConsent(true)}>
                    Allow the assistant to use my gaps and roadmap
                  </Button>
                )}
                <p className="text-xs leading-5 text-muted">{status.notice}</p>
              </CardContent>
            </Card>
          ) : null}

          {status ? (
            <Card>
              <CardHeader><h2 className="text-base font-semibold">Today&apos;s allowance</h2></CardHeader>
              <CardContent className="space-y-4 text-sm">
                <Meter
                  label="Messages left"
                  remaining={status.budget.messages_remaining}
                  limit={status.budget.messages_limit}
                />
                <Meter
                  label="Tokens left"
                  remaining={status.budget.tokens_remaining}
                  limit={status.budget.tokens_limit}
                />
                <p className="text-xs text-muted">Resets at {resetTime(status.budget.resets_at)}.</p>
              </CardContent>
            </Card>
          ) : null}

          <Card>
            <CardHeader className="flex items-center justify-between gap-2">
              <h2 className="text-base font-semibold">Conversations</h2>
              <Button variant="secondary" size="small" onClick={newConversation} disabled={sending}>
                <MessageSquarePlus className="size-4" aria-hidden="true" /> New
              </Button>
            </CardHeader>
            <CardContent>
              {sessions.length === 0 ? (
                <p className="text-sm text-muted">No conversations yet.</p>
              ) : (
                <ul className="space-y-1">
                  {sessions.map((session) => (
                    <li key={session.id}>
                      <button
                        type="button"
                        onClick={() => void openSession(session.id)}
                        aria-current={session.id === activeId ? "true" : undefined}
                        disabled={sending}
                        className="min-h-11 w-full truncate rounded-md px-3 py-2 text-left text-sm hover:bg-paper focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ink aria-[current=true]:bg-paper aria-[current=true]:font-semibold"
                      >
                        {session.preview ?? "New conversation"}
                      </button>
                    </li>
                  ))}
                </ul>
              )}
              {activeId ? (
                <div className="mt-3 border-t border-line pt-3">
                  {confirmDelete ? (
                    <div className="flex flex-wrap gap-2">
                      <Button variant="danger" size="small" onClick={() => void removeConversation()}>
                        Delete this conversation
                      </Button>
                      <Button variant="secondary" size="small" onClick={() => setConfirmDelete(false)}>Keep it</Button>
                    </div>
                  ) : (
                    <Button variant="quiet" size="small" onClick={() => setConfirmDelete(true)} disabled={sending}>
                      <Trash2 className="size-4" aria-hidden="true" /> Delete conversation
                    </Button>
                  )}
                </div>
              ) : null}
            </CardContent>
          </Card>
        </div>

        <Card className="order-1 flex min-h-[28rem] min-w-0 flex-col lg:order-2">
          <CardContent className="flex-1 space-y-4" >
            <div role="log" aria-live="polite" aria-relevant="additions text" aria-label="Conversation" className="space-y-4">
              {messages.length === 0 ? (
                <div className="space-y-3 py-6">
                  <p className="text-sm text-muted">Start with a question, or try one of these:</p>
                  <ul className="flex flex-wrap gap-2">
                    {EXAMPLES.map((example) => (
                      <li key={example}>
                        <Button variant="secondary" size="small" disabled={cannotAsk} onClick={() => setDraft(example)}>
                          {example}
                        </Button>
                      </li>
                    ))}
                  </ul>
                </div>
              ) : (
                messages.map((message) => <MessageView key={message.id} message={message} />)
              )}
            </div>
            <div ref={logEnd} />
          </CardContent>
          <form
            className="space-y-2 border-t border-line p-4"
            onSubmit={(event) => {
              event.preventDefault();
              void send(draft);
            }}
          >
            <label htmlFor="assistant-question" className="text-sm font-medium">Ask a question</label>
            <textarea
              id="assistant-question"
              value={draft}
              onChange={(event) => setDraft(event.target.value)}
              onKeyDown={onKeyDown}
              rows={3}
              disabled={unavailable || Boolean(blocked)}
              aria-describedby="assistant-question-help"
              className="min-h-24 w-full rounded-md border border-line bg-white p-3 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ink disabled:opacity-60"
            />
            <div className="flex flex-wrap items-center justify-between gap-2">
              <p id="assistant-question-help" className={tooLong ? "text-xs text-red-ink" : "text-xs text-muted"}>
                {blocked
                  ? `${blocked} It resets at ${status ? resetTime(status.budget.resets_at) : "midnight UTC"}.`
                  : `${draft.length}/${MAX_QUESTION} characters. Enter sends, Shift+Enter adds a line.`}
              </p>
              {sending ? (
                <Button type="button" variant="secondary" onClick={() => abort.current?.abort()}>
                  <Square className="size-4" aria-hidden="true" /> Stop
                </Button>
              ) : (
                <Button type="submit" disabled={cannotAsk || !draft.trim() || tooLong}>
                  <Send className="size-4" aria-hidden="true" /> Send
                </Button>
              )}
            </div>
          </form>
        </Card>
      </div>
    </div>
  );
}

function resetTimeFrom(error: ApiError): string {
  const iso = (error.details as { resets_at?: string } | undefined)?.resets_at;
  return iso ? resetTime(iso) : "midnight UTC";
}

function Meter({ label, remaining, limit }: { label: string; remaining: number; limit: number }) {
  const labelId = useId();
  const percent = limit > 0 ? Math.round((remaining / limit) * 100) : 0;
  return (
    <div>
      <div className="mb-1 flex justify-between gap-2">
        <span id={labelId}>{label}</span>
        <span className="font-medium">{remaining.toLocaleString()} of {limit.toLocaleString()}</span>
      </div>
      <div
        role="progressbar"
        aria-labelledby={labelId}
        aria-valuemin={0}
        aria-valuemax={limit}
        aria-valuenow={remaining}
        aria-valuetext={`${remaining} of ${limit}`}
        className="h-2 overflow-hidden rounded-full bg-paper"
      >
        <div className="h-full bg-ink" style={{ width: `${percent}%` }} />
      </div>
    </div>
  );
}
