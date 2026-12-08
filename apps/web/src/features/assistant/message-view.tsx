import { Fragment } from "react";
import { ExternalLink, LoaderCircle, ShieldCheck } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import type { ChatMessage, Citation } from "./types";

const TOOL_LABELS: Record<string, string> = {
  search_sources: "Searched documents",
  get_skill_demand: "Checked demand data",
  get_top_skills: "Checked top skills",
  get_skill_trend: "Checked the trend",
  get_forecast: "Checked the forecast",
  get_my_gap: "Read your gap report",
  get_my_roadmap: "Read your roadmap",
};
const SOURCE_LABELS: Record<string, string> = {
  learning_resource: "Learning resource",
  curriculum_unit: "Curriculum",
  job_posting: "Job posting",
  platform_doc: "Help page",
};

export function toolLabel(name: string): string {
  return TOOL_LABELS[name] ?? "Looked something up";
}

/** The answer text with each valid [n] turned into a link to its source. Text is never HTML. */
export function AnswerText({ message }: { message: ChatMessage }) {
  const known = new Set(message.citations.map((c) => c.n));
  const parts = message.content.split(/(\[\d{1,3}\])/);
  return (
    <p className="whitespace-pre-wrap break-words text-sm leading-6">
      {parts.map((part, index) => {
        const match = /^\[(\d{1,3})\]$/.exec(part);
        const n = match ? Number(match[1]) : null;
        if (n !== null && known.has(n)) {
          return (
            <a
              key={index}
              href={`#source-${message.id}-${n}`}
              className="mx-0.5 inline-flex min-h-6 min-w-6 items-center justify-center rounded px-1 text-xs font-semibold text-ink underline decoration-1 underline-offset-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ink"
              aria-label={`Source ${n}`}
              onClick={(event) => {
                event.preventDefault();
                document.getElementById(`source-${message.id}-${n}`)?.focus();
              }}
            >
              [{n}]
            </a>
          );
        }
        return <Fragment key={index}>{part}</Fragment>;
      })}
    </p>
  );
}

function SourceItem({ messageId, citation }: { messageId: string; citation: Citation }) {
  return (
    <li
      id={`source-${messageId}-${citation.n}`}
      tabIndex={-1}
      className="rounded-md border border-line bg-paper p-3 text-xs focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ink"
    >
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-semibold">[{citation.n}]</span>
        <span className="font-medium">{citation.title}</span>
        <Badge>{SOURCE_LABELS[citation.source_type] ?? citation.source_type}</Badge>
        {citation.url ? (
          <a
            href={citation.url}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex min-h-6 items-center gap-1 underline underline-offset-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ink"
          >
            Open source<span className="sr-only"> (opens in a new tab)</span>
            <ExternalLink className="size-3" aria-hidden="true" />
          </a>
        ) : null}
      </div>
      <details className="mt-2">
        <summary className="min-h-6 cursor-pointer text-muted">Show the passage used</summary>
        <p className="mt-1 whitespace-pre-wrap break-words text-muted">{citation.excerpt}</p>
      </details>
    </li>
  );
}

export function MessageView({ message }: { message: ChatMessage }) {
  if (message.role === "user") {
    return (
      <div className="ml-auto max-w-[85%] rounded-xl bg-ink px-4 py-3 text-white">
        <p className="whitespace-pre-wrap break-words text-sm leading-6">{message.content}</p>
      </div>
    );
  }
  const streaming = message.status === "streaming";
  return (
    <article className="max-w-[92%] rounded-xl border border-line bg-white px-4 py-3" aria-label="Assistant reply">
      {message.tools && message.tools.length > 0 ? (
        <ul className="mb-2 flex flex-wrap gap-1.5" aria-label="Lookups made">
          {message.tools.map((name, i) => (
            <li key={`${name}-${i}`}>
              <Badge>{toolLabel(name)}</Badge>
            </li>
          ))}
        </ul>
      ) : null}
      {message.content ? <AnswerText message={message} /> : null}
      {streaming && !message.content ? (
        <p className="flex items-center gap-2 text-sm text-muted" role="status">
          <LoaderCircle className="size-4 animate-spin" aria-hidden="true" />
          Looking things up…
        </p>
      ) : null}
      {message.status === "error" ? (
        <p className="text-sm text-red-ink" role="alert">
          {message.error_text ?? "The assistant could not answer. Please try again."}
        </p>
      ) : null}
      {message.status === "cancelled" ? <p className="mt-1 text-xs text-muted">You stopped this reply.</p> : null}
      {message.withheld_sentences > 0 ? (
        <p className="mt-2 flex items-start gap-1.5 rounded-md bg-yellow-soft p-2 text-xs text-yellow-ink">
          <ShieldCheck className="mt-0.5 size-3.5 shrink-0" aria-hidden="true" />
          {message.withheld_sentences === 1
            ? "One statement was removed because it could not be verified against the data."
            : `${message.withheld_sentences} statements were removed because they could not be verified against the data.`}
        </p>
      ) : null}
      {message.used_personal_context ? (
        <p className="mt-2 text-xs text-muted">This answer used your gap report or roadmap.</p>
      ) : null}
      {message.citations.length > 0 ? (
        <section className="mt-3" aria-label="Sources">
          <h3 className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-muted">Sources</h3>
          <ol className="space-y-2">
            {message.citations.map((citation) => (
              <SourceItem key={citation.n} messageId={message.id} citation={citation} />
            ))}
          </ol>
        </section>
      ) : null}
    </article>
  );
}
