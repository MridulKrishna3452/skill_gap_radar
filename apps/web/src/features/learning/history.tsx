import { Button } from "@/components/ui/button";
import { day, label, targetName } from "./labels";
import type { EvidenceEvent, ProgressEvent, Roadmap, RoadmapSummary } from "./types";

export function ProgressList({ events }: { events: ProgressEvent[] }) {
  if (!events.length) return <p className="mt-3 text-sm text-muted">No progress recorded yet.</p>;
  return (
    <ol className="mt-3 divide-y divide-line">
      {events.map((event) => (
        <li key={event.id} className="py-3 first:pt-0 last:pb-0">
          <p className="font-medium">
            {event.skill_name}: {event.from_status ? label(event.from_status) : "New"} → {label(event.to_status)}
          </p>
          <p className="mt-1 text-xs text-muted">
            {day(event.occurred_at)} · revision {event.revision}
            {event.target_date ? ` · target ${day(event.target_date)}` : ""}
          </p>
        </li>
      ))}
    </ol>
  );
}

function evidenceText(event: EvidenceEvent): string {
  if (event.source_type === "self_reported" && event.evidence_state === "missing") {
    return "Removed from your skill list";
  }
  const state = label(event.evidence_state);
  if (event.proficiency_snapshot != null && event.previous_proficiency_snapshot != null) {
    return `${state}: self-rating ${event.previous_proficiency_snapshot} → ${event.proficiency_snapshot}`;
  }
  return event.previous_state && event.previous_state !== event.evidence_state
    ? `${label(event.previous_state)} → ${state}`
    : state;
}

export function HistoryView({
  evidence,
  progress,
  revisions,
  roadmap,
  onOpenRevision,
}: {
  evidence: EvidenceEvent[];
  progress: ProgressEvent[];
  revisions: RoadmapSummary[];
  roadmap: Roadmap | null;
  onOpenRevision: (id: string) => void;
}) {
  return (
    <div className="grid gap-5 lg:grid-cols-2">
      <section className="rounded-xl border border-line bg-white p-5" aria-labelledby="evidence-title">
        <h2 id="evidence-title" className="text-xl font-semibold">Skill evidence over time</h2>
        <p className="mt-1 text-sm text-muted">
          Changes from resumes, Cowork comparisons and your skill list. Finishing a roadmap item is
          not evidence and never appears here.
        </p>
        {evidence.length === 0 && <p className="mt-3 text-sm text-muted">No evidence changes recorded yet.</p>}
        <ol className="mt-3 divide-y divide-line">
          {evidence.map((event) => (
            <li key={event.id} className="py-3 first:pt-0 last:pb-0">
              <p className="font-medium">{event.skill_name}: {evidenceText(event)}</p>
              <p className="mt-1 text-xs text-muted">{label(event.source_type)} · {day(event.observed_at)}</p>
            </li>
          ))}
        </ol>
      </section>
      <div className="grid content-start gap-5">
        <section className="rounded-xl border border-line bg-white p-5" aria-labelledby="progress-title">
          <h2 id="progress-title" className="text-xl font-semibold">Learning progress history</h2>
          <p className="mt-1 text-sm text-muted">Self-reported, across all revisions of the selected roadmap.</p>
          <ProgressList events={progress} />
        </section>
        {roadmap && revisions.length > 0 && (
          <section className="rounded-xl border border-line bg-white p-5" aria-labelledby="revisions-title">
            <h2 id="revisions-title" className="text-xl font-semibold">Roadmap revisions</h2>
            <ul className="mt-3 divide-y divide-line">
              {revisions.map((row) => (
                <li key={row.id} className="flex flex-wrap items-center justify-between gap-2 py-2 text-sm">
                  <span>
                    Revision {row.revision} · {targetName(row.target)} · {day(row.generated_at)} · {row.status}
                  </span>
                  <Button
                    type="button"
                    size="small"
                    variant="secondary"
                    disabled={row.id === roadmap.id}
                    aria-label={`${row.id === roadmap.id ? "Viewing" : "View"} revision ${row.revision} of ${targetName(row.target)}`}
                    onClick={() => onOpenRevision(row.id)}
                  >
                    {row.id === roadmap.id ? "Viewing" : "View"}
                  </Button>
                </li>
              ))}
            </ul>
          </section>
        )}
      </div>
    </div>
  );
}
