"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { ArrowRight, LoaderCircle, RefreshCw } from "lucide-react";
import { Button } from "@/components/ui/button";
import { ApiError, apiRequest } from "@/lib/api/client";
import type { Job, Page } from "@/lib/api/types";
import { ConfirmDialog, type Confirmation } from "./confirm-dialog";
import { GapAnalysis } from "./gap-analysis";
import { HistoryView, ProgressList } from "./history";
import { label, percent, targetName, targetValue } from "./labels";
import { RoadmapTimeline } from "./roadmap-timeline";
import type {
  EvidenceEvent,
  Gap,
  ItemPatch,
  ProgressEvent,
  Roadmap,
  RoadmapItem,
  RoadmapSummary,
  Role,
} from "./types";

type View = "roadmap" | "gaps" | "history";
const VIEWS: { id: View; title: string }[] = [
  { id: "roadmap", title: "Roadmap" },
  { id: "gaps", title: "Gap analysis" },
  { id: "history", title: "History" },
];
const SELECT = "min-h-11 w-full min-w-0 rounded-md border border-line bg-white px-3 text-sm";

function jobsPath(query: string): string {
  const params = new URLSearchParams({ limit: "100" });
  if (query.trim()) params.set("q", query.trim());
  if (process.env.NEXT_PUBLIC_INCLUDE_SYNTHETIC_JOBS === "true") params.set("include_synthetic", "true");
  return `/jobs?${params.toString()}`;
}

function targetBody(target: string): { job_id: number } | { role_slug: string } {
  return target.startsWith("job:") ? { job_id: Number(target.slice(4)) } : { role_slug: target.slice(5) };
}

function gapPath(target: string): string {
  return target.startsWith("job:")
    ? `/gaps/me?job_id=${target.slice(4)}`
    : `/gaps/me?role=${encodeURIComponent(target.slice(5))}`;
}

function message(error: unknown, fallback: string): string {
  return error instanceof ApiError ? error.message : fallback;
}

/** Lets the server drop a duplicate when the same request is retried. */
function requestKey(): string | undefined {
  return globalThis.crypto?.randomUUID?.();
}

const CHANGE_GROUPS = [
  ["new_items", "New skills"],
  ["newly_supported", "Now supported by evidence"],
  ["newly_missing", "Evidence no longer found"],
  ["completed_items", "Completed work kept"],
  ["existing_items", "Carried over"],
  ["no_longer_required", "No longer required"],
] as const;

export function RoadmapsWorkspace() {
  const [roles, setRoles] = useState<Role[]>([]);
  const [jobs, setJobs] = useState<Job[]>([]);
  const [jobQuery, setJobQuery] = useState("");
  const [summaries, setSummaries] = useState<RoadmapSummary[]>([]);
  const [roadmap, setRoadmap] = useState<Roadmap | null>(null);
  const [progress, setProgress] = useState<ProgressEvent[]>([]);
  const [evidence, setEvidence] = useState<EvidenceEvent[]>([]);
  const [target, setTarget] = useState("");
  const [gap, setGap] = useState<Gap | null>(null);
  const [gapLoading, setGapLoading] = useState(false);
  const [view, setView] = useState<View>("roadmap");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [confirmation, setConfirmation] = useState<Confirmation | null>(null);
  // Responses can arrive out of order; only the latest request of each kind is shown.
  const gapRequest = useRef(0);
  const roadmapRequest = useRef(0);
  const pendingKey = useRef<{ signature: string; key: string | undefined } | null>(null);

  const loadGap = useCallback(async (value: string) => {
    const sequence = ++gapRequest.current;
    setGap(null);
    if (!value) return setGapLoading(false);
    setGapLoading(true);
    try {
      const result = await apiRequest<Gap>(gapPath(value));
      if (sequence === gapRequest.current) setGap(result);
    } catch (err) {
      if (sequence === gapRequest.current) setError(message(err, "Skill gaps could not be loaded."));
    } finally {
      if (sequence === gapRequest.current) setGapLoading(false);
    }
  }, []);

  const openRoadmap = useCallback(async (id: string) => {
    const sequence = ++roadmapRequest.current;
    try {
      const [detail, events] = await Promise.all([
        apiRequest<Roadmap>(`/me/roadmaps/${id}`),
        apiRequest<{ items: ProgressEvent[] }>(`/me/roadmaps/${id}/progress`),
      ]);
      if (sequence !== roadmapRequest.current) return;
      setRoadmap(detail);
      setProgress(events.items);
    } catch (err) {
      if (sequence === roadmapRequest.current) setError(message(err, "The roadmap could not be loaded."));
    }
  }, []);

  const refreshLists = useCallback(async () => {
    const [list, history] = await Promise.all([
      apiRequest<{ items: RoadmapSummary[] }>("/me/roadmaps?limit=100"),
      apiRequest<{ items: EvidenceEvent[] }>("/me/skill-development?limit=50"),
    ]);
    setSummaries(list.items);
    setEvidence(history.items);
    return list.items;
  }, []);

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const [roleRows, rows] = await Promise.all([apiRequest<Role[]>("/roles"), refreshLists()]);
      setRoles(roleRows);
      const current = rows.find((row) => row.status === "active");
      if (current) {
        setTarget(targetValue(current.target));
        await Promise.all([openRoadmap(current.id), loadGap(targetValue(current.target))]);
      }
    } catch (err) {
      setError(message(err, "Your learning roadmap could not be loaded."));
    } finally {
      setLoading(false);
    }
  }, [refreshLists, openRoadmap, loadGap]);

  useEffect(() => {
    const timer = window.setTimeout(() => void load(), 0);
    return () => window.clearTimeout(timer);
  }, [load]);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      apiRequest<Page<Job>>(jobsPath(jobQuery))
        .then((page) => setJobs(page.items))
        .catch((err: unknown) => setError(message(err, "Jobs could not be searched.")));
    }, 300);
    return () => window.clearTimeout(timer);
  }, [jobQuery]);

  function chooseTarget(value: string) {
    setTarget(value);
    setError("");
    setNotice("");
    void loadGap(value);
  }

  function chooseRoadmap(id: string) {
    setError("");
    setNotice("");
    const row = summaries.find((summary) => summary.id === id);
    if (row) {
      setTarget(targetValue(row.target));
      void loadGap(targetValue(row.target));
    }
    void openRoadmap(id);
  }

  /** Create a roadmap, or a new revision of `from` for the given target. */
  async function generate(value: string, from?: Roadmap) {
    setBusy(true);
    setError("");
    setNotice("");
    const signature = `${from?.id ?? "new"}:${value}`;
    if (pendingKey.current?.signature !== signature) pendingKey.current = { signature, key: requestKey() };
    try {
      const body = { ...targetBody(value), request_key: pendingKey.current.key };
      const result = await apiRequest<Roadmap>(
        from ? `/me/roadmaps/${from.id}/recalculate` : "/me/roadmaps",
        { method: "POST", body },
      );
      pendingKey.current = null;
      roadmapRequest.current += 1;
      setRoadmap(result);
      setTarget(targetValue(result.target));
      setView("roadmap");
      setNotice(
        from
          ? `Revision ${result.revision} created. Earlier revisions and your progress are kept.`
          : "Your roadmap is ready.",
      );
      const events = await apiRequest<{ items: ProgressEvent[] }>(`/me/roadmaps/${result.id}/progress`);
      setProgress(events.items);
      await Promise.all([refreshLists(), loadGap(targetValue(result.target))]);
    } catch (err) {
      setError(message(err, "The roadmap could not be generated."));
    } finally {
      setBusy(false);
    }
  }

  async function save(item: RoadmapItem, values: ItemPatch) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const updated = await apiRequest<Roadmap>(`/roadmap-items/${item.id}`, {
        method: "PATCH",
        body: { ...values, request_key: requestKey() },
      });
      setRoadmap(updated);
      setNotice(
        values.status ? `${item.skill_name} marked ${label(values.status).toLowerCase()}.` : `Dates saved for ${item.skill_name}.`,
      );
      const events = await apiRequest<{ items: ProgressEvent[] }>(`/me/roadmaps/${updated.id}/progress`);
      setProgress(events.items);
      await refreshLists();
    } catch (err) {
      setError(message(err, "Progress was not saved."));
    } finally {
      setBusy(false);
    }
  }

  function change(item: RoadmapItem, values: ItemPatch) {
    if (values.status === "completed") {
      setConfirmation({
        title: "Record learning progress?",
        body: `Marking ${item.skill_name} completed records your own report. It does not verify the skill or change your proficiency.`,
        action: "Confirm completion",
        onConfirm: () => void save(item, values),
      });
    } else if (values.status === "skipped") {
      setConfirmation({
        title: "Skip this skill?",
        body: `${item.skill_name} stays in the roadmap and still counts toward the total. You can resume it later.`,
        action: "Skip skill",
        onConfirm: () => void save(item, values),
      });
    } else {
      void save(item, values);
    }
  }

  function confirmRecalculation(current: Roadmap, value: string) {
    const moved = value !== targetValue(current.target);
    setConfirmation({
      title: moved ? "Move this roadmap to the new target?" : "Recalculate this roadmap?",
      body: "This creates a new revision from your current skills and evidence. Completed work, dates and history are kept.",
      action: moved ? "Change target" : "Create new revision",
      onConfirm: () => void generate(value, current),
    });
  }

  if (loading) {
    return (
      <p role="status" className="flex min-h-64 items-center justify-center gap-2 text-sm text-muted">
        <LoaderCircle className="size-4 animate-spin" aria-hidden="true" /> Loading your skill evidence and roadmaps
      </p>
    );
  }

  const active = summaries.filter((row) => row.status === "active");
  const editable = roadmap?.status === "active";
  const items = roadmap?.milestones.flatMap((milestone) => milestone.items).filter((item) => item.is_required) ?? [];
  // Resume what is in progress first, then the earliest item that has not been started.
  const next = items.find((item) => item.status === "in_progress") ?? items.find((item) => item.status === "not_started");
  const hasPlan = active.some((row) => targetValue(row.target) === target);
  const stats = roadmap && [
    ["Active roadmaps", String(active.length)],
    ["Overall completion", percent(roadmap.overall_progress)],
    ["Skills to learn", String(items.filter((item) => item.status !== "completed").length)],
    ["Completed", String(roadmap.completed_items)],
    ["In progress", String(items.filter((item) => item.status === "in_progress").length)],
    ["Next recommended", next?.skill_name ?? "Nothing pending"],
  ];

  return (
    <div className="mx-auto max-w-5xl">
      <header className="border-b border-line pb-6">
        <h1 className="text-4xl font-semibold tracking-tight">Learning roadmap</h1>
        <p className="mt-3 max-w-2xl text-muted">
          Compare your recorded skills with a role or job, then work through the gaps in order.
        </p>
        <div className="mt-5 grid gap-3 md:grid-cols-2">
          <label className="grid gap-1 text-sm font-medium">
            Search job postings
            <input className={SELECT} value={jobQuery} onChange={(event) => setJobQuery(event.target.value)} placeholder="Job title" autoComplete="off" />
          </label>
          <label className="grid min-w-0 gap-1 text-sm font-medium">
            Target role or job
            <select aria-label="Target role or job" className={SELECT} value={target} onChange={(event) => chooseTarget(event.target.value)}>
              <option value="">Choose a role or job</option>
              <optgroup label="Roles">
                {roles.map((role) => <option key={role.slug} value={`role:${role.slug}`}>{role.name}</option>)}
              </optgroup>
              <optgroup label="Job postings">
                {jobs.map((job) => <option key={job.id} value={`job:${job.id}`}>{job.title}{job.company ? ` · ${job.company}` : ""}</option>)}
              </optgroup>
              {/* Keep the chosen job selectable when a search hides it. */}
              {roadmap?.target.type === "job" && !jobs.some((job) => job.id === roadmap.target.id) && (
                <option value={targetValue(roadmap.target)}>{targetName(roadmap.target)}</option>
              )}
            </select>
          </label>
        </div>
        <div className="mt-4 flex flex-wrap gap-2">
          {!hasPlan && (
            <Button disabled={busy || !target || !gap?.skills.length} onClick={() => void generate(target)}>
              Build my roadmap <ArrowRight className="size-4" aria-hidden="true" />
            </Button>
          )}
          {roadmap && editable && (
            <Button variant={hasPlan ? "primary" : "secondary"} disabled={busy} onClick={() => confirmRecalculation(roadmap, targetValue(roadmap.target))}>
              <RefreshCw className="size-4" aria-hidden="true" /> Recalculate
            </Button>
          )}
          {roadmap && editable && target && !hasPlan && (
            <Button variant="quiet" disabled={busy || !gap?.skills.length} onClick={() => confirmRecalculation(roadmap, target)}>
              Change this roadmap to the selected target
            </Button>
          )}
        </div>
      </header>

      <div aria-live="polite">
        {notice && <p className="mt-5 rounded-md bg-green-soft p-3 text-sm text-green-ink">{notice}</p>}
        {busy && <p className="mt-3 text-sm text-muted">Saving…</p>}
      </div>
      {error && (
        <div role="alert" className="mt-5 flex flex-wrap items-center justify-between gap-3 rounded-md bg-red-soft p-3 text-sm text-red-ink">
          <span>{error}</span>
          <Button size="small" variant="secondary" onClick={() => void load()}>Retry</Button>
        </div>
      )}

      {active.length > 1 && (
        <nav aria-label="Your active roadmaps" className="mt-5">
          <ul className="flex flex-wrap gap-2">
            {active.map((row) => (
              <li key={row.id}>
                <Button size="small" variant={row.id === roadmap?.id ? "primary" : "secondary"} aria-current={row.id === roadmap?.id ? "true" : undefined} onClick={() => chooseRoadmap(row.id)}>
                  {targetName(row.target)} · {percent(row.overall_progress)}
                </Button>
              </li>
            ))}
          </ul>
        </nav>
      )}

      {stats && (
        <dl className="mt-6 grid grid-cols-2 gap-3 md:grid-cols-3" aria-label="Roadmap overview">
          {stats.map(([name, value]) => (
            <div key={name} className="min-w-0 rounded-lg border border-line bg-white p-4">
              <dt className="text-sm text-muted">{name}</dt>
              <dd className="mt-1 break-words text-xl font-semibold">{value}</dd>
            </div>
          ))}
        </dl>
      )}

      <div role="group" aria-label="Roadmap views" className="mt-6 flex flex-wrap gap-2 border-b border-line pb-3">
        {VIEWS.map((entry) => (
          <Button key={entry.id} size="small" variant={view === entry.id ? "primary" : "quiet"} aria-pressed={view === entry.id} onClick={() => setView(entry.id)}>
            {entry.title}
          </Button>
        ))}
      </div>

      <div className="mt-6">
        {view === "gaps" &&
          (gapLoading ? (
            <p role="status" className="text-sm text-muted">Comparing your skills with this target…</p>
          ) : gap ? (
            <GapAnalysis gap={gap} />
          ) : (
            <p className="text-sm text-muted">Choose a role or job to see your skill gaps.</p>
          ))}

        {view === "history" && (
          <HistoryView evidence={evidence} progress={progress} revisions={summaries} roadmap={roadmap} onOpenRevision={chooseRoadmap} />
        )}

        {view === "roadmap" && !roadmap && (
          <section className="rounded-xl border border-line bg-white p-6">
            <h2 className="text-xl font-semibold">No roadmap yet</h2>
            <p className="mt-2 text-sm text-muted">
              Choose a target role or job above, check the gap analysis, then build your roadmap.
            </p>
            {gap && gap.skills.length === 0 && (
              <p className="mt-2 text-sm text-muted">There is not enough data to plan this target yet.</p>
            )}
          </section>
        )}

        {view === "roadmap" && roadmap && (
          <>
            <div className="mb-5">
              <h2 className="text-2xl font-semibold">{targetName(roadmap.target)}</h2>
              <p className="mt-1 text-sm text-muted">
                {roadmap.target_type === "job" ? "Job roadmap" : "Role roadmap"} · revision {roadmap.revision} · generated{" "}
                {new Date(roadmap.generated_at).toLocaleDateString()} · {roadmap.completed_items}/{roadmap.total_items} complete
              </p>
              <progress className="mt-3 h-2 w-full accent-ink" value={roadmap.overall_progress} max={1} aria-label="Overall roadmap progress" />
            </div>
            {!editable && (
              <p className="mb-4 rounded-md bg-yellow-soft p-3 text-sm text-yellow-ink">
                You are viewing an earlier revision. It is read-only.
              </p>
            )}
            {roadmap.is_stale && editable && (
              <p className="mb-4 rounded-md bg-yellow-soft p-3 text-sm text-yellow-ink">
                Your skills, resume or target changed. Recalculate to use the latest information.
              </p>
            )}
            {roadmap.changes && (
              <section className="mb-5 rounded-lg border border-line bg-white p-4" aria-labelledby="changes-title">
                <h3 id="changes-title" className="font-semibold">What changed in this revision</h3>
                <dl className="mt-2 grid gap-1 text-sm">
                  {CHANGE_GROUPS.map(([key, title]) =>
                    roadmap.changes?.[key].length ? (
                      <div key={key}>
                        <dt className="inline font-medium">{title}: </dt>
                        <dd className="inline text-muted">{roadmap.changes[key].join(", ")}</dd>
                      </div>
                    ) : null,
                  )}
                </dl>
              </section>
            )}
            <RoadmapTimeline milestones={roadmap.milestones} readOnly={!editable} busy={busy} onChange={change} />
            <section className="mt-6 rounded-xl border border-line bg-white p-5" aria-labelledby="recent-title">
              <h2 id="recent-title" className="text-lg font-semibold">Recent learning progress</h2>
              <ProgressList events={progress.slice(0, 5)} />
            </section>
          </>
        )}
      </div>

      <ConfirmDialog request={confirmation} onClose={() => setConfirmation(null)} />
    </div>
  );
}
