import { formatRupees } from "../lib/money.js";

function level(budget) {
  const used = budget.spent_paise + budget.reserved_paise;
  if (used > budget.limit_paise) return ["critical", "✕ Over limit"];
  if (used === budget.limit_paise) return ["serious", "! Limit reached"];
  if (budget.percent_used >= 90) return ["serious", "! Almost used up"];
  if (budget.percent_used >= 80) return ["warning", "! Near limit"];
  return ["normal", "✓ On track"];
}

/** A bar against its limit. The lighter part is money held by pending payments. */
export default function BudgetMeter({ budget, children }) {
  const [kind, label] = level(budget);
  const share = (paise) => Math.min(100, (paise * 100) / budget.limit_paise);
  const spent = share(budget.spent_paise);
  const reserved = Math.min(100 - spent, share(budget.reserved_paise));
  const summary = `${formatRupees(budget.spent_paise)} of ${formatRupees(budget.limit_paise)} spent`;

  return (
    <li className={`meter meter-${kind}`}>
      <div className="meter-head">
        <strong>{budget.name}</strong>
        <span className="meter-status">{label} · {budget.percent_used}%</span>
      </div>
      <div className="meter-track" role="meter" aria-label={`${budget.name} budget`}
        aria-valuemin={0} aria-valuemax={100}
        aria-valuenow={Math.min(100, budget.percent_used)}
        aria-valuetext={`${budget.percent_used}% used. ${summary}`}
        title={`${summary}. Pending: ${formatRupees(budget.reserved_paise)}`}>
        {spent > 0 && <span className="meter-fill" style={{ width: `${spent}%` }} />}
        {reserved > 0 && <span className="meter-pending" style={{ width: `${reserved}%` }} />}
      </div>
      <div className="meter-foot">
        <span>
          {summary}
          {budget.reserved_paise > 0 && ` · ${formatRupees(budget.reserved_paise)} pending`}
        </span>
        <span>
          {budget.remaining_paise >= 0
            ? `${formatRupees(budget.remaining_paise)} left`
            : `${formatRupees(-budget.remaining_paise)} over`}
        </span>
      </div>
      {children}
    </li>
  );
}
