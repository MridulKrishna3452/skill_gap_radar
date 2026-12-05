"use client";

import { FormEvent, useState } from "react";
import { ExternalLink } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { day, label, percent } from "./labels";
import type { ItemPatch, ItemStatus, Milestone, Resource, RoadmapItem } from "./types";

/** Mirrors the transitions the API accepts. */
const NEXT_STATUSES: Record<ItemStatus, ItemStatus[]> = {
  not_started: ["not_started", "in_progress", "completed", "skipped"],
  in_progress: ["not_started", "in_progress", "completed", "skipped"],
  completed: ["completed", "in_progress"],
  skipped: ["skipped", "not_started", "in_progress"],
};

const FIELD = "min-h-11 w-full rounded-md border border-line bg-white px-2 text-sm disabled:opacity-60";

function price(resource: Resource): string {
  if (resource.pricing_status === "free") return "Free";
  if (resource.pricing_status === "paid") return `${resource.currency} ${resource.cost_amount}`;
  return "Price not verified";
}

function ResourceList({ item }: { item: RoadmapItem }) {
  return (
    <div className="mt-4">
      <h5 className="text-sm font-semibold">Learning resources</h5>
      {item.resources.length === 0 && (
        <p className="mt-1 text-sm text-muted">No verified resource is currently available for this skill.</p>
      )}
      <ul className="mt-2 grid gap-2">
        {item.resources.map((resource) => (
          <li key={resource.id} className="rounded-md border border-line p-3 text-sm">
            {resource.canonical_url.startsWith("https://") ? (
              <a
                className="inline-flex items-center gap-1 break-all font-medium underline"
                href={resource.canonical_url}
                target="_blank"
                rel="noopener noreferrer"
              >
                {resource.title}
                <ExternalLink className="size-3 shrink-0" aria-hidden="true" />
                <span className="sr-only">(external site, opens in a new tab)</span>
              </a>
            ) : (
              <span className="font-medium">{resource.title}</span>
            )}
            <p className="mt-1 text-xs text-muted">
              {[
                resource.provider,
                label(resource.resource_type),
                resource.difficulty ?? "Difficulty not stated",
                resource.estimated_hours ? `${Number(resource.estimated_hours)} hours` : "Duration not stated",
                price(resource),
                resource.verified_at ? `Verified ${day(resource.verified_at)}` : "Not verified",
              ].join(" · ")}
            </p>
          </li>
        ))}
      </ul>
      {item.editorial_guidance && (
        <details className="mt-2 rounded-md bg-paper p-3 text-sm">
          <summary className="cursor-pointer font-medium">
            Editorial study guidance (not a verified external course)
          </summary>
          <p className="mt-2 text-muted">
            {item.editorial_guidance.difficulty}, about {item.editorial_guidance.estimated_weeks} weeks. Source:{" "}
            {item.editorial_guidance.content_source}
          </p>
          <ol className="mt-2 list-decimal space-y-1 pl-5">
            {item.editorial_guidance.steps.map((step) => <li key={step}>{step}</li>)}
          </ol>
        </details>
      )}
    </div>
  );
}

function DateForm({ item, disabled, onSave }: { item: RoadmapItem; disabled: boolean; onSave: (values: ItemPatch) => void }) {
  const [start, setStart] = useState(item.start_date ?? "");
  const [target, setTarget] = useState(item.target_date ?? "");
  const invalid = Boolean(start && target && start > target);
  const unchanged = start === (item.start_date ?? "") && target === (item.target_date ?? "");

  function submit(event: FormEvent) {
    event.preventDefault();
    onSave({ start_date: start || null, target_date: target || null });
  }

  return (
    <form onSubmit={submit} className="grid gap-2">
      <label className="grid gap-1 text-xs font-medium">
        Start date
        <input type="date" aria-label={`Start date for ${item.skill_name}`} value={start} disabled={disabled} onChange={(event) => setStart(event.target.value)} className={FIELD} />
      </label>
      <label className="grid gap-1 text-xs font-medium">
        Target date
        <input type="date" aria-label={`Target date for ${item.skill_name}`} value={target} disabled={disabled} onChange={(event) => setTarget(event.target.value)} className={FIELD} />
      </label>
      {invalid && <p role="alert" className="text-xs text-red-ink">Start date must not be after the target date.</p>}
      <Button type="submit" size="small" variant="secondary" disabled={disabled || invalid || unchanged} aria-label={`Save dates for ${item.skill_name}`}>
        Save dates
      </Button>
    </form>
  );
}

type ItemProps = {
  item: RoadmapItem;
  readOnly: boolean;
  busy: boolean;
  onChange: (item: RoadmapItem, values: ItemPatch) => void;
};

function ItemCard({ item, readOnly, busy, onChange }: ItemProps) {
  const locked = readOnly || !item.is_required;
  return (
    <li className="py-5 first:pt-0 last:pb-0">
      <div className="grid gap-4 md:grid-cols-[minmax(0,1fr)_190px]">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <h4 className="text-lg font-semibold">{item.skill_name}</h4>
            <Badge tone={item.status === "completed" ? "green" : item.status === "in_progress" ? "yellow" : "neutral"}>
              {label(item.status)}
            </Badge>
            {item.change === "new" && <Badge tone="ink">New in this revision</Badge>}
            {item.change === "no_longer_required" && <Badge>No longer required</Badge>}
          </div>
          <p className="mt-2 text-xs text-muted">
            {[
              label(item.importance),
              label(item.evidence_state),
              `priority ${item.priority_weight.toFixed(2)}`,
              `${percent(item.gap_fraction)} learning need`,
              item.estimated_hours ? `about ${Number(item.estimated_hours)} hours` : "effort not estimated",
            ].join(" · ")}
          </p>
          <p className="mt-2 text-sm leading-6">
            <span className="font-semibold">Objective: </span>{item.learning_objective}
          </p>
          <p className="mt-1 text-sm leading-6 text-muted">
            <span className="font-semibold">Why: </span>{item.priority_explanation}
          </p>
          <p className="mt-1 text-sm text-muted">
            <span className="font-semibold">Prerequisites: </span>
            {item.prerequisites.length ? item.prerequisites.map((p) => p.name).join(", ") : "None recorded"}
          </p>
          {item.completed_at && <p className="mt-1 text-sm text-muted">Marked completed {day(item.completed_at)}</p>}
          <ResourceList item={item} />
        </div>
        <div className="grid content-start gap-3">
          <label className="grid gap-1 text-xs font-medium">
            Progress
            <select
              aria-label={`Progress for ${item.skill_name}`}
              disabled={busy || locked}
              value={item.status}
              onChange={(event) => onChange(item, { status: event.target.value as ItemStatus })}
              className={FIELD}
            >
              {NEXT_STATUSES[item.status].map((status) => <option key={status} value={status}>{label(status)}</option>)}
            </select>
          </label>
          <DateForm
            key={`${item.id}:${item.start_date}:${item.target_date}`}
            item={item}
            disabled={busy || locked}
            onSave={(values) => onChange(item, values)}
          />
        </div>
      </div>
    </li>
  );
}

export function RoadmapTimeline({ milestones, ...itemProps }: { milestones: Milestone[] } & Omit<ItemProps, "item">) {
  return (
    <ol className="grid gap-5" aria-label="Milestones in learning order">
      {milestones.map((milestone) => (
        <li key={milestone.id} className="rounded-xl border border-line bg-white p-5 sm:p-6">
          <div className="flex flex-wrap items-start justify-between gap-3 border-b border-line pb-4">
            <div className="min-w-0">
              <h3 className="text-xl font-semibold">{milestone.title}</h3>
              <p className="mt-1 text-sm text-muted">{milestone.objective}</p>
              <p className="mt-1 text-xs text-muted">
                {milestone.estimated_hours ? `About ${Number(milestone.estimated_hours)} hours where estimated` : "Effort not estimated"}
                {milestone.target_date ? ` · due ${day(milestone.target_date)}` : ""}
              </p>
            </div>
            {milestone.total_items > 0 && (
              <div className="w-32 text-right text-sm">
                <p>{milestone.completed_items}/{milestone.total_items} complete</p>
                <progress className="h-2 w-full accent-ink" value={milestone.progress} max={1} aria-label={`${milestone.title} progress`} />
              </div>
            )}
          </div>
          <ul className="mt-5 divide-y divide-line">
            {milestone.items.map((item) => <ItemCard key={item.id} item={item} {...itemProps} />)}
          </ul>
        </li>
      ))}
    </ol>
  );
}
