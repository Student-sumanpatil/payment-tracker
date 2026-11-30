import { useState } from "react";

import { formatRupees, parseRupees, toRupeeInput } from "../lib/money.js";
import { Dialog, ErrorNotice, Field } from "./ui.jsx";

/**
 * Shown when the server answers BUDGET_EXCEEDED. The user cancels, or raises
 * every exceeded limit and goes ahead. The server checks the new limits again.
 */
export default function BudgetDialog({ budgets, approveLabel, busy, error, onCancel, onApprove }) {
  const [limits, setLimits] = useState(() => Object.fromEntries(
    budgets.map((b) => [b.budget_id, toRupeeInput(b.minimum_new_limit_paise)]),
  ));
  const increases = budgets.map((b) => ({
    budget_id: b.budget_id,
    new_limit_paise: parseRupees(limits[b.budget_id] ?? toRupeeInput(b.minimum_new_limit_paise)),
  }));
  const enough = increases.every(
    (inc, i) => inc.new_limit_paise >= budgets[i].minimum_new_limit_paise,
  );

  // While a request is on its way, Escape must not claim that it was cancelled.
  return (
    <Dialog title="This goes over your budget" onClose={() => !busy && onCancel()}>
      <form onSubmit={(e) => {
        e.preventDefault();
        if (enough) onApprove(increases);
      }}>
        {budgets.map((b) => (
          <div key={b.budget_id} className="budget-over">
            <strong>{b.name} budget</strong>
            <dl className="facts">
              <dt>Limit</dt><dd>{formatRupees(b.limit_paise)}</dd>
              <dt>Already used</dt><dd>{formatRupees(b.used_paise)}</dd>
              <dt>After this</dt><dd>{formatRupees(b.new_total_paise)}</dd>
            </dl>
            <Field label={`New ${b.name} limit (₹)`}
              hint={`At least ${formatRupees(b.minimum_new_limit_paise)}`}>
              <input inputMode="decimal"
                value={limits[b.budget_id] ?? toRupeeInput(b.minimum_new_limit_paise)}
                onChange={(e) => setLimits({ ...limits, [b.budget_id]: e.target.value })} />
            </Field>
          </div>
        ))}
        <ErrorNotice error={error} />
        <div className="row row-end">
          <button type="button" className="secondary" onClick={onCancel} disabled={busy}>
            Cancel
          </button>
          <button type="submit" disabled={busy || !enough}>{approveLabel}</button>
        </div>
      </form>
    </Dialog>
  );
}
