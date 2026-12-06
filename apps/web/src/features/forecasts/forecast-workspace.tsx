"use client";

import { useCallback, useEffect, useState } from "react";
import { LoaderCircle, RefreshCw } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { ApiError, apiRequest } from "@/lib/api/client";
import type { Page } from "@/lib/api/types";
import { ForecastChart, monthLabel, pct } from "./forecast-chart";
import type { ForecastDetail, ForecastList, ForecastStatus, ScopeStatus, SkillOption } from "./types";

const SELECT = "min-h-11 w-full min-w-0 rounded-md border border-line bg-white px-3 text-sm";
const STATUS_LABEL: Record<ForecastStatus, string> = {
  published: "Forecast published",
  not_publishable: "Not publishable",
  insufficient_data: "Insufficient data",
  not_run: "No forecast run yet",
};
const STATUS_TONE: Record<ForecastStatus, "green" | "yellow" | "neutral"> = {
  published: "green",
  not_publishable: "yellow",
  insufficient_data: "yellow",
  not_run: "neutral",
};

type RoleOption = { slug: string; name: string };

function describe(error: unknown, fallback: string): string {
  return error instanceof ApiError ? error.message : fallback;
}

function signed(value: number): string {
  const points = value * 100;
  return `${points >= 0 ? "+" : "−"}${Math.abs(points).toFixed(1)} points`;
}

export function ForecastWorkspace() {
  const [roles, setRoles] = useState<RoleOption[]>([]);
  const [role, setRole] = useState("");
  const [list, setList] = useState<ForecastList | null>(null);
  const [detail, setDetail] = useState<ForecastDetail | null>(null);
  const [query, setQuery] = useState("");
  const [options, setOptions] = useState<SkillOption[]>([]);
  const [loading, setLoading] = useState(true);
  const [detailLoading, setDetailLoading] = useState(false);
  const [error, setError] = useState("");

  const roleQuery = role ? `&role=${encodeURIComponent(role)}` : "";

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const result = await apiRequest<ForecastList>(`/forecasts?limit=24${roleQuery}`, { authenticated: false });
      setList(result);
    } catch (err) {
      setError(describe(err, "Forecasts could not be loaded."));
    } finally {
      setLoading(false);
    }
  }, [roleQuery]);

  useEffect(() => {
    const timer = window.setTimeout(() => void load(), 0);
    return () => window.clearTimeout(timer);
  }, [load]);

  useEffect(() => {
    apiRequest<RoleOption[]>("/roles", { authenticated: false })
      .then(setRoles)
      .catch(() => undefined);
  }, []);

  useEffect(() => {
    if (query.trim().length < 2) {
      const timer = window.setTimeout(() => setOptions([]), 0);
      return () => window.clearTimeout(timer);
    }
    const timer = window.setTimeout(() => {
      apiRequest<Page<SkillOption>>(`/skills?q=${encodeURIComponent(query.trim())}&limit=6`, { authenticated: false })
        .then((page) => setOptions(page.items))
        .catch(() => setOptions([]));
    }, 250);
    return () => window.clearTimeout(timer);
  }, [query]);

  async function openSkill(slug: string) {
    setDetailLoading(true);
    setError("");
    try {
      setDetail(await apiRequest<ForecastDetail>(`/forecasts/${encodeURIComponent(slug)}?${roleQuery.slice(1)}`, { authenticated: false }));
      setOptions([]);
    } catch (err) {
      setError(describe(err, "This skill's forecast could not be loaded."));
    } finally {
      setDetailLoading(false);
    }
  }

  const run = list?.run ?? null;
  const scope: ScopeStatus | undefined = run?.scopes.find((s) => (s.role_slug ?? "") === role);

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-3xl font-semibold tracking-tight">Demand forecasts</h1>
        <p className="mt-2 max-w-3xl text-sm leading-6 text-muted">
          What share of job postings may mention a skill over the next three months. A forecast appears only when
          there is enough history and the model beat a simple baseline on months it had not seen. Otherwise this page
          says why, and shows no predicted numbers.
        </p>
      </div>

      <div className="max-w-sm">
        <label htmlFor="forecast-role" className="mb-1 block text-sm font-medium">Role</label>
        <select id="forecast-role" className={SELECT} value={role} onChange={(event) => { setRole(event.target.value); setDetail(null); }}>
          <option value="">All roles</option>
          {roles.map((r) => <option key={r.slug} value={r.slug}>{r.name}</option>)}
        </select>
      </div>

      {error ? (
        <div role="alert" className="flex flex-wrap items-center gap-3 rounded-md bg-red-soft p-3 text-sm text-red-ink">
          {error}
          <Button variant="secondary" size="small" onClick={() => void load()}><RefreshCw className="size-4" aria-hidden="true" /> Try again</Button>
        </div>
      ) : null}

      {loading ? (
        <p className="flex items-center gap-2 text-sm text-muted" role="status">
          <LoaderCircle className="size-4 animate-spin" aria-hidden="true" /> Loading forecasts…
        </p>
      ) : list ? (
        <>
          <Card>
            <CardHeader><h2 className="text-base font-semibold">What the data supports</h2></CardHeader>
            <CardContent className="space-y-2 text-sm leading-6">
              {run ? (
                <>
                  <p>
                    <strong>Usable history:</strong>{" "}
                    {scope ? `${scope.valid_months} of ${scope.required_months} consecutive months` : "none"} with at least{" "}
                    {String(run.config.min_postings ?? 30)} postings each
                    {scope?.first_month && scope.last_complete_month
                      ? ` (${monthLabel(scope.first_month)} to ${monthLabel(scope.last_complete_month)})`
                      : ""}
                    .
                  </p>
                  {scope && scope.valid_months < scope.required_months ? (
                    <p className="rounded-md bg-yellow-soft p-3 text-yellow-ink">
                      There is not enough history to forecast {role ? "this role" : "demand"} yet, so no forecast is
                      shown. Months with fewer postings are treated as missing, not as zero, and the latest month is
                      left out because it may be incomplete.
                    </p>
                  ) : null}
                  <p className="text-muted">
                    Latest run {run.finished_at ? new Date(run.finished_at).toLocaleDateString() : ""}
                    {run.data_through ? ` · data through ${monthLabel(run.data_through)}` : ""} ·{" "}
                    {run.counts.published ?? 0} published, {run.counts.not_publishable ?? 0} not publishable,{" "}
                    {run.counts.insufficient_data ?? 0} insufficient data (all roles and roles combined).
                  </p>
                </>
              ) : (
                <p className="rounded-md bg-yellow-soft p-3 text-yellow-ink">{list.message ?? "No forecast has been computed yet."}</p>
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader><h2 className="text-base font-semibold">Look up a skill</h2></CardHeader>
            <CardContent className="space-y-3">
              <div>
                <label htmlFor="forecast-skill" className="mb-1 block text-sm font-medium">Skill</label>
                <Input id="forecast-skill" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="For example Python" autoComplete="off" />
              </div>
              {options.length > 0 ? (
                <ul className="flex flex-wrap gap-2" aria-label="Matching skills">
                  {options.map((option) => (
                    <li key={option.slug}>
                      <Button variant="secondary" size="small" onClick={() => void openSkill(option.slug)}>{option.name}</Button>
                    </li>
                  ))}
                </ul>
              ) : null}
              {detailLoading ? <p className="text-sm text-muted" role="status">Loading…</p> : null}
              {detail ? <SkillPanel detail={detail} /> : null}
            </CardContent>
          </Card>

          {list.items.length > 0 ? (
            <section aria-labelledby="published-heading" className="space-y-3">
              <h2 id="published-heading" className="text-xl font-semibold">Published forecasts</h2>
              <ul className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
                {list.items.map((item) => (
                  <li key={item.skill.slug}>
                    <Card>
                      <CardContent className="space-y-2">
                        <h3 className="text-base font-semibold">{item.skill.name}</h3>
                        <p className="text-sm text-muted">
                          Now {item.last_actual_share !== null ? pct(item.last_actual_share) : "—"} of postings
                          {item.growth !== null ? ` · expected change ${signed(item.growth)}` : ""}
                        </p>
                        <Button
                          variant="secondary"
                          size="small"
                          aria-label={`View forecast for ${item.skill.name}`}
                          onClick={() => void openSkill(item.skill.slug)}
                        >
                          View forecast
                        </Button>
                      </CardContent>
                    </Card>
                  </li>
                ))}
              </ul>
            </section>
          ) : run ? (
            <p className="text-sm text-muted">{list.message ?? "No skill has a published forecast for this selection."}</p>
          ) : null}
        </>
      ) : null}
    </div>
  );
}

function SkillPanel({ detail }: { detail: ForecastDetail }) {
  const m = detail.metrics;
  return (
    <div className="space-y-3 border-t border-line pt-4" aria-live="polite">
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="text-lg font-semibold">{detail.skill.name}</h3>
        <Badge tone={STATUS_TONE[detail.status]}>{STATUS_LABEL[detail.status]}</Badge>
        {detail.role ? <Badge>{detail.role.name}</Badge> : <Badge>All roles</Badge>}
      </div>
      {detail.status !== "published" ? (
        <p className="rounded-md bg-yellow-soft p-3 text-sm text-yellow-ink">
          {detail.reason_text ?? "No forecast is available."}{" "}
          {detail.status === "insufficient_data"
            ? `${detail.history_months} of ${detail.required_months} consecutive months are available.`
            : null}
        </p>
      ) : (
        <p className="text-sm leading-6">
          Expected share of postings over the next three months, with a {Math.round((detail.interval_level ?? 0.8) * 100)}%
          prediction interval. Model: <strong>{detail.model_name?.replaceAll("_", " ")}</strong>.
          {detail.growth !== null ? ` Average change against the last three months: ${signed(detail.growth)}.` : ""}
        </p>
      )}
      <ForecastChart history={detail.history} forecast={detail.points} skill={detail.skill.name} intervalLevel={detail.interval_level} />
      {m && detail.status === "published" ? (
        <dl className="grid gap-2 rounded-md bg-paper p-3 text-sm sm:grid-cols-2">
          <div><dt className="text-xs text-muted">Error on months the model had not seen (sMAPE)</dt><dd>{m.holdout_smape?.toFixed(1)}% (simple baseline: {m.baseline_holdout_smape?.toFixed(1)}%)</dd></div>
          <div><dt className="text-xs text-muted">Average error (percentage points)</dt><dd>{m.holdout_mae !== null ? (m.holdout_mae * 100).toFixed(2) : "—"}</dd></div>
          <div><dt className="text-xs text-muted">History used</dt><dd>{detail.history_months} months ending {detail.last_month ? monthLabel(detail.last_month) : "—"}</dd></div>
          <div><dt className="text-xs text-muted">Backtest errors behind the interval</dt><dd>{m.backtest_errors} per month ahead</dd></div>
        </dl>
      ) : null}
    </div>
  );
}
