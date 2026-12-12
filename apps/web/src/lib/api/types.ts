import type { components } from "./generated";

export type Role = components["schemas"]["MeOut"]["role"];
export type User = Pick<components["schemas"]["MeOut"], "id" | "email" | "role" | "is_active" | "google_linked" | "has_password">;
export type Page<T> = { items: T[]; total: number; limit: number; offset: number };
export type Resume = components["schemas"]["ResumeOut"];
export type Job = components["schemas"]["JobSummary"];
export type CoworkVersion = components["schemas"]["CoworkVersionOut"];
export type Requirement = components["schemas"]["CoworkRequirementOut"];
export type Annotation = components["schemas"]["CoworkAnnotationOut"];
export type Suggestion = components["schemas"]["CoworkSuggestionOut"];
export type CoworkDiff = components["schemas"]["CoworkDiffOut"];
export type CoworkRequirementEvidence = {
  version_id: string;
  start: number;
  end: number;
  quote: string;
  anchor_hash: string;
  color: "green" | "yellow";
  page_refs: Array<Record<string, unknown>>;
};
export type CoworkRequirementDetail = Requirement & {
  explanation: string;
  importance_weight: number;
  eligible_for_score: boolean;
  resume_evidence: CoworkRequirementEvidence[];
};
export type CoworkMatchScore = {
  score: number | null;
  reason: "insufficient_requirements" | "no_resume_evidence" | null;
  requirements_evaluated: number;
  supported_count: number;
  related_count: number;
  missing_count: number;
  formula: string;
};
export type CoworkSession = Omit<components["schemas"]["CoworkSessionDetail"], "job"> & {
  requirements: CoworkRequirementDetail[];
  match_score: CoworkMatchScore;
  job: { title?: string; company?: string | null; description_hash?: string };
};
