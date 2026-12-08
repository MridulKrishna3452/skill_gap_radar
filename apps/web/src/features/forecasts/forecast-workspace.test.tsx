import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { apiRequest } from "@/lib/api/client";
import { ForecastWorkspace } from "./forecast-workspace";
import type { ForecastDetail, ForecastList } from "./types";

vi.mock("@/lib/api/client", async (original) => ({
  ...(await original<typeof import("@/lib/api/client")>()),
  apiRequest: vi.fn(),
}));
const request = vi.mocked(apiRequest);

const python = { id: 1, slug: "python", name: "Python" };
const run = (valid: number) => ({
  id: 1, trigger: "manual", finished_at: "2026-12-06T00:00:00Z", data_through: "2026-10-01",
  model_version: "forecast-1", config: { min_history_months: 18, min_postings: 30 },
  counts: { published: valid >= 18 ? 1 : 0, not_publishable: 0, insufficient_data: valid >= 18 ? 0 : 118 },
  scopes: [{ role_slug: null, valid_months: valid, required_months: 18, first_month: "2026-08-01", last_complete_month: "2026-10-01", low_sample_months: 0 }],
});
const publishedItem = {
  skill: python, role: null, status: "published", reason: null, reason_text: null, history_months: 20,
  required_months: 18, first_month: "2025-01-01", last_month: "2026-08-01", last_actual_share: 0.52,
  model_name: "ets", model_version: "forecast-1", interval_level: 0.8, growth: 0.03,
  metrics: { selection_smape: 5, selection_mae: 0.01, baseline_selection_smape: 9, holdout_smape: 4.2, holdout_mae: 0.012, baseline_holdout_smape: 8.1, backtest_errors: 4 },
  points: [
    { month: "2026-09-01", predicted: 0.54, lower: 0.5, upper: 0.58 },
    { month: "2026-10-01", predicted: 0.55, lower: 0.5, upper: 0.6 },
    { month: "2026-11-01", predicted: 0.56, lower: 0.5, upper: 0.62 },
  ],
};
const history = [
  { month: "2026-06-01", postings: 40, postings_with_skill: 20, share: 0.5, usable: true, partial: false },
  { month: "2026-07-01", postings: 8, postings_with_skill: 5, share: 0.625, usable: false, partial: false },
  { month: "2026-08-01", postings: 60, postings_with_skill: 31, share: 0.52, usable: true, partial: false },
  { month: "2026-09-01", postings: 70, postings_with_skill: 35, share: 0.5, usable: false, partial: true },
];

function fake(list: ForecastList, detail?: ForecastDetail) {
  request.mockImplementation(async (path: string) => {
    if (path.startsWith("/roles")) return [{ slug: "backend-developer", name: "Backend Developer" }];
    if (path.startsWith("/skills")) return { items: [python], total: 1, limit: 6, offset: 0 };
    if (path.startsWith("/forecasts/")) return detail;
    if (path.startsWith("/forecasts")) return list;
    throw new Error(`unexpected ${path}`);
  });
}

beforeEach(() => {
  request.mockReset();
});
afterEach(() => cleanup());

describe("ForecastWorkspace", () => {
  it("says so when no forecast run exists, and shows no numbers", async () => {
    fake({ run: null, items: [], total: 0, limit: 24, offset: 0, message: "No forecast run has been made yet." });
    render(<ForecastWorkspace />);
    expect(await screen.findByText("No forecast run has been made yet.")).toBeTruthy();
    expect(screen.queryByText("Published forecasts")).toBeNull();
  });

  it("explains insufficient history instead of showing a forecast", async () => {
    fake({ run: run(3), items: [], total: 0, limit: 24, offset: 0, message: "No skill has a publishable forecast yet." });
    render(<ForecastWorkspace />);
    expect(await screen.findByText(/3 of 18 consecutive months/)).toBeTruthy();
    expect(screen.getByText(/There is not enough history to forecast/)).toBeTruthy();
    expect(screen.getByText(/treated as missing, not as zero/)).toBeTruthy();
    expect(screen.queryByText("Published forecasts")).toBeNull();
  });

  it("lists published forecasts and opens one with its interval and a data table", async () => {
    const detail = { ...publishedItem, history } as ForecastDetail;
    fake({ run: run(20), items: [publishedItem as never], total: 1, limit: 24, offset: 0, message: null }, detail);
    render(<ForecastWorkspace />);
    expect(await screen.findByText("Published forecasts")).toBeTruthy();
    expect(screen.getByText(/expected change \+3\.0 points/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /View forecast for Python/ }));

    const chart = await screen.findByRole("img", { name: /Share of postings mentioning Python/ });
    expect(chart.getAttribute("aria-label")).toContain("2 usable months");
    expect(chart.getAttribute("aria-label")).toContain("forecast for 3 months");
    expect(screen.getAllByText(/80% prediction interval/).length).toBeGreaterThanOrEqual(2); // text and chart key
    expect(screen.getByText(/4.2% \(simple baseline: 8.1%\)/)).toBeTruthy();

    const table = screen.getByRole("table");
    expect(within(table).getByText("Latest month, possibly incomplete: not used")).toBeTruthy();
    expect(within(table).getByText("Too few postings: not used")).toBeTruthy();
    expect(within(table).getByText(/Forecast, between 50.0% and 58.0%/)).toBeTruthy();
  });

  it("shows the reason and no predictions for a skill that is not forecastable", async () => {
    const detail: ForecastDetail = {
      ...(publishedItem as never as ForecastDetail),
      status: "insufficient_data", reason: "history_too_short",
      reason_text: "Not enough consecutive months with enough postings to forecast.",
      history_months: 3, points: [], growth: null, interval_level: null, metrics: null, model_name: null, history,
    };
    fake({ run: run(3), items: [], total: 0, limit: 24, offset: 0, message: null }, detail);
    render(<ForecastWorkspace />);
    fireEvent.change(await screen.findByLabelText("Skill"), { target: { value: "py" } });
    fireEvent.click(await screen.findByRole("button", { name: "Python" }));
    expect(await screen.findByText("Insufficient data")).toBeTruthy();
    expect(screen.getByText(/3 of 18 consecutive months are available/)).toBeTruthy();
    expect(screen.queryByText(/prediction interval/)).toBeNull();
    expect(screen.queryByText(/Forecast, between/)).toBeNull();
  });

  it("reloads for the chosen role", async () => {
    fake({ run: run(3), items: [], total: 0, limit: 24, offset: 0, message: null });
    render(<ForecastWorkspace />);
    await screen.findByText(/consecutive months/);
    fireEvent.change(await screen.findByLabelText("Role"), { target: { value: "backend-developer" } });
    await waitFor(() =>
      expect(request.mock.calls.some(([p]) => String(p).includes("role=backend-developer"))).toBe(true),
    );
  });

  it("offers a retry when loading fails", async () => {
    request.mockRejectedValue(new Error("down"));
    render(<ForecastWorkspace />);
    expect(await screen.findByRole("alert")).toBeTruthy();
    expect(screen.getByRole("button", { name: /Try again/ })).toBeTruthy();
  });
});
