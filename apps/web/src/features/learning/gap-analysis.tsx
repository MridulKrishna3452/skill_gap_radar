import { Badge } from "@/components/ui/badge";
import { label, percent, targetName } from "./labels";
import type { Gap, GapSkill } from "./types";

const GROUPS: { title: string; hint: string; states: string[] }[] = [
  {
    title: "Missing or no recorded evidence",
    hint: "Nothing we hold shows these. That does not mean you do not know them.",
    states: ["missing", "no_recorded_evidence"],
  },
  {
    title: "Related skills",
    hint: "You have something close, but nothing that shows this skill directly.",
    states: ["related"],
  },
  {
    title: "Self-declared",
    hint: "You added these yourself. They are not backed by resume evidence.",
    states: ["self_declared"],
  },
  {
    title: "Supported by evidence",
    hint: "Your resume or confirmed skills mention these. A mention is not proof of mastery.",
    states: ["supported", "resume_supported"],
  },
];

function SkillCard({ skill, postings }: { skill: GapSkill; postings: number }) {
  const tone = ["missing", "no_recorded_evidence"].includes(skill.evidence_state)
    ? "red"
    : skill.evidence_state === "related" || skill.evidence_state === "self_declared"
      ? "yellow"
      : "green";
  return (
    <li className="min-w-0 rounded-lg border border-line bg-white p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h4 className="font-semibold">{skill.name}</h4>
        <Badge tone={tone}>{label(skill.evidence_state)}</Badge>
      </div>
      <dl className="mt-3 grid grid-cols-2 gap-x-3 gap-y-1 text-xs">
        <dt className="text-muted">Importance</dt>
        <dd>{label(skill.importance)}</dd>
        <dt className="text-muted">Priority score</dt>
        <dd>{skill.priority_weight.toFixed(2)} ({percent(skill.gap_fraction)} learning need)</dd>
        <dt className="text-muted">Demand</dt>
        <dd>
          {skill.demand_share == null
            ? "Not enough data"
            : `${skill.demand_postings} of ${postings} postings (${percent(skill.demand_share)})`}
        </dd>
        <dt className="text-muted">Evidence source</dt>
        <dd>{skill.evidence_sources.length ? skill.evidence_sources.map(label).join(", ") : "None"}</dd>
        {skill.learning_status && (
          <>
            <dt className="text-muted">Your progress</dt>
            <dd>{label(skill.learning_status)} (self-reported)</dd>
          </>
        )}
        <dt className="text-muted">Reviewed resources</dt>
        <dd>{skill.reviewed_resource_count || "None yet"}</dd>
      </dl>
      <p className="mt-3 text-sm leading-6">{skill.explanation}</p>
    </li>
  );
}

export function GapAnalysis({ gap }: { gap: Gap }) {
  const postings = gap.demand_window.postings ?? 0;
  return (
    <section aria-labelledby="gap-title">
      <h2 id="gap-title" className="text-2xl font-semibold">Skills for {targetName(gap.target)}</h2>
      <p className="mt-2 text-sm text-muted">
        {gap.skills.length} target skills. {postings} job postings in the demand window.
        {gap.cowork_session_id ? " Includes your current Cowork comparison for this job." : ""}
        {gap.resume_id ? "" : " No parsed resume yet, so only your skill list is used."}
      </p>
      {gap.low_sample && (
        <p className="mt-3 rounded-md bg-yellow-soft p-3 text-sm text-yellow-ink">
          Low confidence: too few postings to measure demand, so demand does not affect priority.
        </p>
      )}
      <details className="mt-3 text-sm">
        <summary className="cursor-pointer font-medium">How priority is calculated</summary>
        <p className="mt-2 text-muted">{gap.formula}</p>
      </details>
      {gap.skills.length === 0 && (
        <p className="mt-5 rounded-lg border border-line bg-white p-5 text-sm">
          There is not enough data for this target yet: it has no listed skills and too little demand
          data. Choose another role or a specific job.
        </p>
      )}
      {GROUPS.map((group) => {
        const skills = gap.skills.filter((skill) => group.states.includes(skill.evidence_state));
        if (!skills.length) return null;
        return (
          <section key={group.title} className="mt-6">
            <h3 className="text-lg font-semibold">{group.title} ({skills.length})</h3>
            <p className="mt-1 text-sm text-muted">{group.hint}</p>
            <ul className="mt-3 grid gap-3 md:grid-cols-2">
              {skills.map((skill) => <SkillCard key={skill.skill_id} skill={skill} postings={postings} />)}
            </ul>
          </section>
        );
      })}
    </section>
  );
}
