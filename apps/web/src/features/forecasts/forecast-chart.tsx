import type { ForecastPoint, HistoryPoint } from "./types";

const W = 640;
const H = 260;
const PAD = { left: 52, right: 16, top: 16, bottom: 44 };

export function monthLabel(iso: string): string {
  const [year, month] = iso.split("-").map(Number);
  return new Date(Date.UTC(year, month - 1, 1)).toLocaleDateString("en", { month: "short", year: "numeric", timeZone: "UTC" });
}

export function pct(value: number, digits = 1): string {
  return `${(value * 100).toFixed(digits)}%`;
}

/**
 * Share of postings over time. Solid line: months with enough postings. Hollow marks: months too
 * small to trust, or the partial latest month. Dashed line and band: the forecast and its
 * prediction interval, drawn only when the forecast was published. A data table below carries
 * the same numbers, so nothing depends on seeing the chart.
 */
export function ForecastChart({
  history,
  forecast,
  skill,
  intervalLevel,
}: {
  history: HistoryPoint[];
  forecast: ForecastPoint[];
  skill: string;
  intervalLevel: number | null;
}) {
  const months = [...history.map((h) => h.month), ...forecast.map((f) => f.month)];
  if (months.length === 0) return <p className="text-sm text-muted">No monthly data is stored for this skill yet.</p>;
  const ceiling = Math.max(0.05, ...history.map((h) => h.share), ...forecast.map((f) => f.upper)) * 1.15;
  const x = (month: string) =>
    PAD.left + (months.indexOf(month) / Math.max(1, months.length - 1)) * (W - PAD.left - PAD.right);
  const y = (value: number) => PAD.top + (1 - value / ceiling) * (H - PAD.top - PAD.bottom);
  const usable = history.filter((h) => h.usable);
  const line = usable.map((h) => `${x(h.month)},${y(h.share)}`).join(" ");
  const band =
    forecast.length > 0
      ? [
          ...forecast.map((f) => `${x(f.month)},${y(f.upper)}`),
          ...[...forecast].reverse().map((f) => `${x(f.month)},${y(f.lower)}`),
        ].join(" ")
      : "";
  const bridge = usable.length > 0 && forecast.length > 0 ? usable[usable.length - 1] : null;
  const forecastLine = forecast.length
    ? [...(bridge ? [`${x(bridge.month)},${y(bridge.share)}`] : []), ...forecast.map((f) => `${x(f.month)},${y(f.predicted)}`)].join(" ")
    : "";
  const ticks = [0, 0.5, 1].map((t) => t * ceiling);
  const labelEvery = Math.max(1, Math.ceil(months.length / 6));
  const summary =
    `Share of postings mentioning ${skill}, by month. ${usable.length} usable months` +
    (forecast.length ? `, then a forecast for ${forecast.length} months with prediction intervals.` : ", no forecast.");

  return (
    <figure className="space-y-3">
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={summary} className="h-auto w-full">
        {ticks.map((tick) => (
          <g key={tick}>
            <line x1={PAD.left} x2={W - PAD.right} y1={y(tick)} y2={y(tick)} stroke="#d9e2e4" strokeWidth="1" />
            <text x={PAD.left - 8} y={y(tick) + 4} textAnchor="end" fontSize="11" fill="#61747d">{pct(tick, 0)}</text>
          </g>
        ))}
        {months.map((month, index) =>
          index % labelEvery === 0 ? (
            <text key={month} x={x(month)} y={H - 18} textAnchor="middle" fontSize="11" fill="#61747d">{monthLabel(month)}</text>
          ) : null,
        )}
        {band ? <polygon points={band} fill="#175b3c" fillOpacity="0.16" /> : null}
        {line ? <polyline points={line} fill="none" stroke="#172a36" strokeWidth="2" /> : null}
        {forecastLine ? <polyline points={forecastLine} fill="none" stroke="#175b3c" strokeWidth="2" strokeDasharray="6 4" /> : null}
        {history.map((h) => (
          <circle
            key={h.month}
            cx={x(h.month)}
            cy={y(h.share)}
            r={h.usable ? 3 : 4}
            fill={h.usable ? "#172a36" : "white"}
            stroke={h.usable ? "#172a36" : "#74520b"}
            strokeWidth="1.5"
          />
        ))}
        {forecast.map((f) => <circle key={f.month} cx={x(f.month)} cy={y(f.predicted)} r="3" fill="#175b3c" />)}
      </svg>
      <ul className="flex flex-wrap gap-x-5 gap-y-1 text-xs text-muted" aria-label="Chart key">
        <li>● Months with enough postings</li>
        <li><span style={{ color: "#74520b" }}>○</span> Too few postings, or the latest incomplete month (not used)</li>
        {forecast.length ? <li>- - Forecast, shaded band = {Math.round((intervalLevel ?? 0.8) * 100)}% prediction interval</li> : null}
      </ul>
      <details>
        <summary className="min-h-11 cursor-pointer py-2 text-sm font-medium">Show the data as a table</summary>
        <div className="overflow-x-auto">
          <table className="w-full min-w-[28rem] text-left text-sm">
            <caption className="sr-only">Monthly share of postings mentioning {skill}</caption>
            <thead>
              <tr className="border-b border-line text-xs text-muted">
                <th scope="col" className="py-2 pr-3">Month</th>
                <th scope="col" className="py-2 pr-3">Share</th>
                <th scope="col" className="py-2 pr-3">Postings</th>
                <th scope="col" className="py-2">Note</th>
              </tr>
            </thead>
            <tbody>
              {history.map((h) => (
                <tr key={h.month} className="border-b border-line/60">
                  <th scope="row" className="py-2 pr-3 font-normal">{monthLabel(h.month)}</th>
                  <td className="py-2 pr-3">{pct(h.share)}</td>
                  <td className="py-2 pr-3">{h.postings_with_skill} of {h.postings}</td>
                  <td className="py-2 text-xs text-muted">
                    {h.partial ? "Latest month, possibly incomplete: not used" : h.usable ? "Used" : "Too few postings: not used"}
                  </td>
                </tr>
              ))}
              {forecast.map((f) => (
                <tr key={f.month} className="border-b border-line/60">
                  <th scope="row" className="py-2 pr-3 font-normal">{monthLabel(f.month)}</th>
                  <td className="py-2 pr-3">{pct(f.predicted)}</td>
                  <td className="py-2 pr-3">—</td>
                  <td className="py-2 text-xs text-muted">Forecast, between {pct(f.lower)} and {pct(f.upper)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </figure>
  );
}
