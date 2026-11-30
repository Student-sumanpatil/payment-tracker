// Dashboard charts. Colour has one job each:
//   blue = digital, orange = cash (the same in every chart),
//   violet = category totals (one measure, so one colour).
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

import { formatDay } from "../lib/dates.js";
import { axisTicks, compactRupees, formatRupees, percentOf } from "../lib/money.js";

export function Legend() {
  return (
    <ul className="legend">
      <li><span className="swatch swatch-digital" aria-hidden="true" />Digital</li>
      <li><span className="swatch swatch-cash" aria-hidden="true" />Cash</li>
    </ul>
  );
}

function TableView({ columns, rows }) {
  return (
    <details className="table-view">
      <summary>Show as table</summary>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>{columns.map((c, i) => <th key={c} className={i ? "num" : ""}>{c}</th>)}</tr>
          </thead>
          <tbody>
            {rows.map(([first, ...rest]) => (
              <tr key={first}>
                <td>{first}</td>
                {rest.map((cell, i) => <td key={columns[i + 1]} className="num">{cell}</td>)}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </details>
  );
}

/** Ranked horizontal bars, largest first. */
export function CategoryBars({ categories }) {
  const total = categories.reduce((sum, c) => sum + c.total_paise, 0);
  const largest = Math.max(...categories.map((c) => c.total_paise));
  return (
    <>
      <ul className="bars">
        {categories.map((c) => (
          <li key={c.name} tabIndex={0} className="bar-row">
            <span className="bar-name">{c.name}</span>
            <span className="bar-track" aria-hidden="true">
              <span className="bar-fill" style={{ width: `${(c.total_paise * 100) / largest}%` }} />
            </span>
            <span className="bar-value">
              {formatRupees(c.total_paise)}
              <small>{percentOf(c.total_paise, total)}</small>
            </span>
            <span className="tip" role="tooltip">
              <strong>{formatRupees(c.total_paise)}</strong> {c.name}
              <br />
              Digital {formatRupees(c.digital_paise)} · Cash {formatRupees(c.cash_paise)}
              <br />
              {c.count} {c.count === 1 ? "expense" : "expenses"}
            </span>
          </li>
        ))}
      </ul>
      <TableView columns={["Category", "Digital", "Cash", "Total"]}
        rows={categories.map((c) => [c.name, formatRupees(c.digital_paise),
          formatRupees(c.cash_paise), formatRupees(c.total_paise)])} />
    </>
  );
}

/** One thin bar split into digital and cash, with the figures beside it. */
export function SplitBar({ digital, cash }) {
  const total = digital + cash;
  const parts = [["digital", "Digital", digital], ["cash", "Cash", cash]];
  return (
    <>
      <div className="split" role="img"
        aria-label={parts.map(([, name, v]) => `${name} ${percentOf(v, total)}`).join(", ")}>
        {parts.filter(([, , value]) => value > 0).map(([key, name, value]) => (
          <span key={key} className={`split-part split-${key}`} style={{ flexGrow: value }}
            title={`${name}: ${formatRupees(value)} (${percentOf(value, total)})`} />
        ))}
      </div>
      <ul className="split-figures">
        {parts.map(([key, name, value]) => (
          <li key={key}>
            <span className={`swatch swatch-${key}`} aria-hidden="true" />
            {name}
            <strong>{formatRupees(value)}</strong>
            <small>{percentOf(value, total)}</small>
          </li>
        ))}
      </ul>
    </>
  );
}

/** One segment of a stacked column: rounded at the top, 2px gap between parts. */
function Segment({ x, y, width, height, fill, payload, series }) {
  if (!height || height <= 0) return null;
  const isTop = series === "cash" || !payload.cash;
  const gap = series === "cash" && payload.digital > 0 ? 2 : 0;
  const h = Math.max(height - gap, 1);
  const r = isTop ? Math.min(4, h, width / 2) : 0;
  const d = `M${x},${y + h} V${y + r} Q${x},${y} ${x + r},${y} H${x + width - r} `
    + `Q${x + width},${y} ${x + width},${y + r} V${y + h} Z`;
  return <path d={d} fill={fill} />;
}

function TrendTooltip({ active, payload }) {
  if (!active || !payload?.length) return null;
  const point = payload[0].payload;
  return (
    <div className="chart-tip">
      <div className="muted">{point.title}</div>
      <div><span className="key key-digital" /><strong>{formatRupees(point.digital)}</strong> Digital</div>
      <div><span className="key key-cash" /><strong>{formatRupees(point.cash)}</strong> Cash</div>
      <div className="chart-tip-total"><strong>{formatRupees(point.total)}</strong> Total</div>
    </div>
  );
}

export function TrendChart({ trends }) {
  const weekly = trends.period === "week";
  const data = trends.points.map((p) => ({
    label: formatDay(p.start, weekly
      ? { day: "numeric", month: "short" }
      : { month: "short" }),
    title: weekly ? `Week from ${formatDay(p.start)}`
      : formatDay(p.start, { month: "long", year: "numeric" }),
    digital: p.digital_paise,
    cash: p.cash_paise,
    total: p.total_paise,
  }));
  const axisText = { fill: "var(--text-secondary)", fontSize: 12 };
  const ticks = axisTicks(Math.max(...data.map((d) => d.total)));

  return (
    <>
      <Legend />
      <div className="chart">
        <ResponsiveContainer width="100%" height={260}>
          <BarChart data={data} margin={{ top: 8, right: 4, left: 0, bottom: 0 }}>
            <CartesianGrid vertical={false} stroke="var(--grid)" />
            <XAxis dataKey="label" tick={axisText} tickLine={false}
              axisLine={{ stroke: "var(--axis)" }} />
            <YAxis tickFormatter={compactRupees} tick={axisText} tickLine={false}
              axisLine={false} width={56} ticks={ticks} domain={[0, ticks.at(-1)]} />
            <Tooltip content={<TrendTooltip />} cursor={{ fill: "var(--hover)" }} />
            {["digital", "cash"].map((series) => (
              <Bar key={series} dataKey={series} stackId="spend" maxBarSize={24}
                fill={`var(--${series})`} isAnimationActive={false}
                shape={(props) => <Segment {...props} series={series} />} />
            ))}
          </BarChart>
        </ResponsiveContainer>
      </div>
      <p className="hint">The last column is the current {trends.period} so far.</p>
      <TableView columns={[weekly ? "Week from" : "Month", "Digital", "Cash", "Total"]}
        rows={data.map((d) => [weekly ? d.label : d.title, formatRupees(d.digital),
          formatRupees(d.cash), formatRupees(d.total)])} />
    </>
  );
}
