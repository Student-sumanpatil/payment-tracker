import { useState } from "react";

import BudgetMeter from "../components/BudgetMeter.jsx";
import { useNotifications } from "../components/notifications.jsx";
import { Card, CategorySelect, ErrorNotice, Field } from "../components/ui.jsx";
import { api } from "../lib/api.js";
import { monthName, thisMonth } from "../lib/dates.js";
import { useLoad } from "../lib/hooks.js";
import { parseRupees, toRupeeInput } from "../lib/money.js";

export default function Budgets() {
  const [month, setMonth] = useState(thisMonth);
  const { latestId, refresh } = useNotifications();
  const categories = useLoad(() => api("/categories"), []);
  const budgets = useLoad(() => api(`/budgets?month=${month}`), [month, latestId]);
  const changed = () => {
    budgets.reload();
    refresh();
  };

  return (
    <>
      <div className="page-head">
        <h1>Budgets</h1>
        <label className="inline">
          Month
          <input type="month" value={month}
            onChange={(e) => /^20\d\d-(0[1-9]|1[0-2])$/.test(e.target.value)
              && setMonth(e.target.value)} />
        </label>
      </div>
      <div className="grid">
        <Card title={monthName(month)} busy={budgets.loading}>
          <ErrorNotice error={budgets.error || categories.error} />
          {budgets.data?.length === 0 && <p className="empty">No budget set for this month.</p>}
          <ul className="meters">
            {budgets.data?.map((b) => (
              <BudgetMeter key={b.id} budget={b}>
                <EditLimit budget={b} onSaved={changed} />
              </BudgetMeter>
            ))}
          </ul>
        </Card>
        <Card title="New budget">
          {categories.data
            && <NewBudget month={month} categories={categories.data} onSaved={changed} />}
          <p className="hint">
            You get an alert at 80% and 90%, and when a limit is exceeded. A payment that would
            go over asks you to cancel or raise the limit.
          </p>
        </Card>
      </div>
    </>
  );
}

function NewBudget({ month, categories, onSaved }) {
  const [categoryId, setCategoryId] = useState(null);
  const [limit, setLimit] = useState("");
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);

  async function submit(event) {
    event.preventDefault();
    const paise = parseRupees(limit);
    if (!paise) {
      setError({ message: "Enter a limit such as 5000" });
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await api("/budgets", {
        method: "POST", body: { month, category_id: categoryId, limit_paise: paise },
      });
      setLimit("");
      onSaved();
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit}>
      <Field label="Applies to">
        <CategorySelect categories={categories} value={categoryId} onChange={setCategoryId}
          emptyLabel="Overall (all spending)" />
      </Field>
      <Field label="Monthly limit (₹)">
        <input required inputMode="decimal" value={limit}
          onChange={(e) => setLimit(e.target.value)} />
      </Field>
      <ErrorNotice error={error} />
      <button type="submit" disabled={busy}>Create budget</button>
    </form>
  );
}

function EditLimit({ budget, onSaved }) {
  const [value, setValue] = useState(null); // null: not editing
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);

  if (value === null) {
    return (
      <button type="button" className="link"
        onClick={() => setValue(toRupeeInput(budget.limit_paise))}>
        Change limit
      </button>
    );
  }

  async function submit(event) {
    event.preventDefault();
    const paise = parseRupees(value);
    if (!paise) {
      setError({ message: "Enter a limit such as 5000" });
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await api(`/budgets/${budget.id}`, { method: "PATCH", body: { limit_paise: paise } });
      setValue(null);
      onSaved();
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <form className="row" onSubmit={submit}>
        <input aria-label={`New ${budget.name} limit in rupees`} inputMode="decimal" autoFocus
          value={value} onChange={(e) => setValue(e.target.value)} />
        <button type="submit" className="small" disabled={busy}>Save</button>
        <button type="button" className="secondary small" onClick={() => setValue(null)}>
          Cancel
        </button>
      </form>
      <ErrorNotice error={error} />
    </>
  );
}
