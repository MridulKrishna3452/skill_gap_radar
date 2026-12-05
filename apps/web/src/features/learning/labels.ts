import type { Target } from "./types";

const LABELS: Record<string, string> = {
  supported: "Direct resume evidence",
  resume_supported: "Mentioned in resume",
  self_declared: "Self-declared",
  related: "Related skill only",
  missing: "No evidence found",
  no_recorded_evidence: "No recorded evidence",
  required: "Required",
  nice_to_have: "Nice to have",
  unspecified: "Importance not stated",
  role_core: "Core role skill",
  not_started: "Not started",
  in_progress: "In progress",
  completed: "Completed",
  skipped: "Skipped",
  parsed_resume_evidence: "Parsed resume",
  confirmed_skill_inventory: "Skills you confirmed from a resume",
  self_declared_inventory: "Your self-declared skills",
  cowork_resume_comparison: "Cowork comparison",
  related_skill_in_taxonomy: "Related skill in the taxonomy",
  resume: "Resume",
  cowork: "Cowork comparison",
  self_reported: "Your skill list",
};

export function label(value: string): string {
  return LABELS[value] ?? value.replaceAll("_", " ");
}

export function targetName(target: Target): string {
  const name = target.name ?? target.title ?? "Target";
  return target.company ? `${name} · ${target.company}` : name;
}

export function targetValue(target: Target): string {
  return target.type === "job" ? `job:${target.id}` : `role:${target.slug}`;
}

export function percent(fraction: number): string {
  return `${Math.round(fraction * 100)}%`;
}

export function day(value: string): string {
  return new Date(value).toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
}
