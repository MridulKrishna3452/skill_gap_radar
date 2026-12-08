export type ForecastStatus = "published" | "not_publishable" | "insufficient_data" | "not_run";

export type ForecastPoint = { month: string; predicted: number; lower: number; upper: number };
export type HistoryPoint = {
  month: string;
  postings: number;
  postings_with_skill: number;
  share: number;
  usable: boolean;
  partial: boolean;
};
export type ForecastMetrics = {
  selection_smape: number | null;
  selection_mae: number | null;
  baseline_selection_smape: number | null;
  holdout_smape: number | null;
  holdout_mae: number | null;
  baseline_holdout_smape: number | null;
  backtest_errors: number;
};
export type Forecast = {
  skill: { id: number; slug: string; name: string };
  role: { id: number; slug: string; name: string } | null;
  status: ForecastStatus;
  reason: string | null;
  reason_text: string | null;
  history_months: number;
  required_months: number;
  first_month: string | null;
  last_month: string | null;
  last_actual_share: number | null;
  model_name: string | null;
  model_version: string | null;
  interval_level: number | null;
  metrics: ForecastMetrics | null;
  growth: number | null;
  points: ForecastPoint[];
};
export type ForecastDetail = Forecast & { history: HistoryPoint[] };
export type ScopeStatus = {
  role_slug: string | null;
  valid_months: number;
  required_months: number;
  first_month: string | null;
  last_complete_month: string | null;
  low_sample_months: number;
};
export type ForecastRun = {
  id: number;
  trigger: string;
  finished_at: string | null;
  data_through: string | null;
  model_version: string;
  config: Record<string, unknown>;
  counts: Record<string, number>;
  scopes: ScopeStatus[];
};
export type ForecastList = {
  run: ForecastRun | null;
  items: Forecast[];
  total: number;
  limit: number;
  offset: number;
  message: string | null;
};
export type SkillOption = { id: number; slug: string; name: string };
