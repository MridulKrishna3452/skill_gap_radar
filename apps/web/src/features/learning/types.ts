import type { components } from "@/lib/api/generated";

type Schemas = components["schemas"];

/** The API returns `target` as a free-form object; these are the fields it sends. */
export type Target = {
  type: "role" | "job";
  id: number;
  slug?: string | null;
  name?: string | null;
  title?: string | null;
  company?: string | null;
  url?: string | null;
};

export type Role = { id: number; slug: string; name: string };
export type GapSkill = Schemas["LearningGapSkillOut"];
export type Gap = Omit<Schemas["LearningGapResponse"], "target" | "demand_window"> & {
  target: Target;
  demand_window: { postings?: number; months?: number; start?: string | null; end_exclusive?: string | null };
};
export type RoadmapSummary = Omit<Schemas["RoadmapSummaryOut"], "target"> & { target: Target };
export type RoadmapItem = Omit<Schemas["RoadmapItemOut"], "prerequisites" | "editorial_guidance"> & {
  prerequisites: { skill_id: number; slug: string; name: string }[];
  editorial_guidance: {
    difficulty: string;
    estimated_weeks: number;
    steps: string[];
    content_source: string;
  } | null;
};
export type Resource = RoadmapItem["resources"][number];
export type Milestone = Omit<Schemas["RoadmapMilestoneOut"], "items"> & { items: RoadmapItem[] };
export type Roadmap = Omit<Schemas["RoadmapOut"], "target" | "milestones"> & {
  target: Target;
  milestones: Milestone[];
};
export type ProgressEvent = Schemas["ProgressEventOut"];
export type EvidenceEvent = Schemas["SkillDevelopmentEvidenceOut"];
export type ItemStatus = RoadmapItem["status"];
export type ItemPatch = { status?: ItemStatus; start_date?: string | null; target_date?: string | null };
