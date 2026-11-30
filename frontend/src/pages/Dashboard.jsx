import { useState } from "react";
import { Link } from "react-router-dom";

import BudgetMeter from "../components/BudgetMeter.jsx";
import { CategoryBars, SplitBar, TrendChart } from "../components/charts.jsx";
import { useNotifications } from "../components/notifications.jsx";
import { Card, ErrorNotice, Notice, SignedAmount, StatusBadge } from "../components/ui.jsx";
import { api, download } from "../lib/api.js";
import { formatDateTime, monthName, thisMonth } from "../lib/dates.js";
import { useLoad } from "../lib/hooks.js";
import { formatRupees } from "../lib/money.js";

export default function Dashboard() {
  const [month, setMonth] = useState(thisMonth);
  const [period, setPeriod] = useState("month");
  const [downloadError, setDownloadError] = useState(null);
  const { latestId } = useNotifications(); // new activity reloads the figures

  const overview = useLoad(async () => {
    const [summary, categories, budgets] = await Promise.all([
      api(`/dashboard/summary?month=${month}`),
      api(`/dashboard/categories?month=${month}`),
      api(`/budgets?month=${month}`),
    ]);
    return { summary, categories, budgets };
  }, [month, latestId]);
  const trends = useLoad(
    () => api(`/dashboard/trends?period=${period}&count=${period === "week" ? 8 : 6}`),
    [period, latestId],
  );
  const recent = useLoad(() => api("/transactions?limit=10"), [latestId]);

  const { summary, categories, budgets } = overview.data ?? {};

  return (
    <>
      <div className="page-head">
        <h1>Dashboard</h1>
        <label className="inline">
          Month
          <input type="month" value={month} max={thisMonth()}
            onChange={(e) => /^20\d\d-(0[1-9]|1[0-2])$/.test(e.target.value)
              && setMonth(e.target.value)} />
        </label>
        <button type="button" className="secondary" onClick={() => {
          setDownloadError(null);
          download(`/reports/expenses.csv?month=${month}`, `expenses-${month}.csv`)
            .catch(setDownloadError);
        }}>
          Download CSV
        </button>
      </div>
      <ErrorNotice error={overview.error || recent.error || downloadError} />
      {!overview.data && overview.loading && <p>Loading…</p>}

      {summary && (
        <div className={overview.loading ? "is-loading" : ""}>
          {summary.balance_paise === 0 && summary.total_expense_paise === 0 && (
            <Notice>
              Start by <Link to="/accounts">adding an account and some simulated money</Link>.
            </Notice>
          )}
          <div className="tiles">
            <div className="card tile tile-hero">
              <span className="tile-label">Available balance now</span>
              <span className="tile-value" data-testid="available">
                {formatRupees(summary.available_paise)}
              </span>
              <span className="hint">
                Total {formatRupees(summary.balance_paise)}
                {summary.held_paise > 0
                  && ` · ${formatRupees(summary.held_paise)} held for pending payments`}
              </span>
            </div>
            <div className="card tile">
              <span className="tile-label">Expenses in {monthName(summary.month)}</span>
              <span className="tile-value" data-testid="expenses">
                {formatRupees(summary.expense_paise)}
              </span>
              <span className="hint">All time {formatRupees(summary.total_expense_paise)}</span>
            </div>
            <div className="card tile">
              <span className="tile-label">Income in {monthName(summary.month)}</span>
              <span className="tile-value" data-testid="income">
                {formatRupees(summary.income_paise)}
              </span>
              <span className="hint">
                All time {formatRupees(summary.total_income_paise)} · money received from others
              </span>
            </div>
          </div>

          <div className="grid">
            <Card title="Spending by category">
              {categories.length
                ? <CategoryBars categories={categories} />
                : <p className="empty">No spending in this month.</p>}
            </Card>
            <div className="stack">
              <Card title="Digital and cash">
                {summary.expense_paise
                  ? <SplitBar digital={summary.digital_paise} cash={summary.cash_paise} />
                  : <p className="empty">No spending in this month.</p>}
              </Card>
              <Card title="Budgets" actions={<Link to="/budgets">Manage</Link>}>
                {budgets.length ? (
                  <ul className="meters">
                    {budgets.map((b) => <BudgetMeter key={b.id} budget={b} />)}
                  </ul>
                ) : <p className="empty">No budget set for this month.</p>}
              </Card>
            </div>
          </div>
        </div>
      )}

      <Card title={period === "week" ? "Spending, last 8 weeks" : "Spending, last 6 months"}
        busy={trends.loading && !trends.data}
        actions={(
          <div className="segmented" role="group" aria-label="Trend period">
            {[["week", "Weekly"], ["month", "Monthly"]].map(([value, label]) => (
              <button key={value} type="button" aria-pressed={period === value}
                onClick={() => setPeriod(value)}>{label}</button>
            ))}
          </div>
        )}>
        <ErrorNotice error={trends.error} />
        {trends.data && <TrendChart trends={trends.data} />}
      </Card>

      <Card title="Recent transactions" actions={<Link to="/history">See all</Link>}>
        {recent.data?.items.length === 0 && <p className="empty">No transactions yet.</p>}
        {recent.data?.items.length > 0 && (
          <div className="table-wrap">
            <table>
              <thead>
                <tr><th>When</th><th>With</th><th className="wide-only">Category</th><th>Status</th>
                  <th className="num">Amount</th></tr>
              </thead>
              <tbody>
                {recent.data.items.map((t) => (
                  <tr key={t.txn_ref}>
                    <td className="nowrap">{formatDateTime(t.created_at)}</td>
                    <td>{t.counterparty_name}</td>
                    <td className="wide-only">{t.category_name ?? "—"}</td>
                    <td><StatusBadge status={t.status} /></td>
                    <td className="num"><SignedAmount item={t} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </>
  );
}
