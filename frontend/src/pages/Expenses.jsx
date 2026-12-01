// Cash and digital spending in one list. Only cash entries can be edited here.
import { useState } from "react";

import BudgetDialog from "../components/BudgetDialog.jsx";
import { useNotifications } from "../components/notifications.jsx";
import { Card, CategorySelect, Dialog, ErrorNotice, Field, Notice } from "../components/ui.jsx";
import { api, download } from "../lib/api.js";
import { methodNote } from "../lib/categories.js";
import { formatDay, monthName, thisMonth, todayIndia } from "../lib/dates.js";
import { useLoad } from "../lib/hooks.js";
import { formatRupees, parseRupees, toRupeeInput } from "../lib/money.js";

export default function Expenses() {
  const [month, setMonth] = useState(thisMonth);
  const [editing, setEditing] = useState(null);
  const [deleting, setDeleting] = useState(null);
  const [saved, setSaved] = useState("");
  const [actionError, setActionError] = useState(null);
  const [busy, setBusy] = useState(false);
  const { latestId, refresh } = useNotifications();
  const categories = useLoad(() => api("/categories"), []);
  const list = useLoad(() => api(`/expenses?month=${month}`), [month, latestId]);

  function changed(message) {
    setSaved(message);
    list.reload();
    refresh(); // budget alerts appear immediately
  }

  async function remove() {
    setBusy(true);
    setActionError(null);
    try {
      await api(`/cash-expenses/${deleting.reference}`, { method: "DELETE" });
      setDeleting(null);
      changed("Cash expense deleted.");
    } catch (e) {
      setActionError(e);
    } finally {
      setBusy(false);
    }
  }

  const total = list.data?.reduce((sum, e) => sum + e.amount_paise, 0) ?? 0;

  return (
    <>
      <div className="page-head">
        <h1>Expenses</h1>
        <label className="inline">
          Month
          <input type="month" value={month} max={thisMonth()}
            onChange={(e) => /^20\d\d-(0[1-9]|1[0-2])$/.test(e.target.value)
              && setMonth(e.target.value)} />
        </label>
        <button type="button" className="secondary" onClick={() => {
          setActionError(null);
          download(`/reports/expenses.csv?month=${month}`, `expenses-${month}.csv`)
            .catch(setActionError);
        }}>
          Download CSV
        </button>
      </div>

      <Card title="Add a cash expense">
        {categories.data && (
          <CashForm categories={categories.data} submitLabel="Add expense" inline
            onSaved={(entry) => {
              setMonth(entry.spent_on.slice(0, 7));
              changed(`Saved ${formatRupees(entry.amount_paise)} under ${entry.category_name} `
                + `(${methodNote(entry.category_method, entry.category_confidence)}).`);
            }} />
        )}
        {saved && <Notice kind="good">{saved}</Notice>}
      </Card>

      <Card title={`All expenses in ${monthName(month)}`} busy={list.loading}
        actions={<strong>Total {formatRupees(total)}</strong>}>
        <ErrorNotice error={list.error || categories.error || (!deleting && actionError)} />
        {!list.data && list.loading && <p className="muted">Loading…</p>}
        {list.data?.length === 0 && <p className="empty">No expenses in this month.</p>}
        {list.data?.length > 0 && (
          <div className="table-wrap">
            <table className="stacked">
              <thead>
                <tr><th>Date</th><th>Paid by</th><th>Paid to / description</th><th>Category</th>
                  <th className="num">Amount</th><th><span className="sr-only">Actions</span></th></tr>
              </thead>
              <tbody>
                {list.data.map((e) => (
                  <tr key={`${e.source}-${e.reference}`}>
                    <td className="cell-when nowrap">{formatDay(e.spent_on)}</td>
                    <td className="cell-status nowrap">
                      <span className={`swatch swatch-${e.source.toLowerCase()}`} aria-hidden="true" />
                      {e.source === "CASH" ? "Cash" : "Digital"}
                    </td>
                    <td className="cell-who">
                      {e.payee && <strong>{e.payee}</strong>}
                      <div>{e.description}</div>
                    </td>
                    <td className="cell-category">{e.category_name}</td>
                    <td className="cell-amount num">{formatRupees(e.amount_paise)}</td>
                    <td className="cell-actions nowrap">
                      {e.source === "CASH" && (
                        <>
                          <button type="button" className="link" onClick={() => setEditing(e)}>
                            Edit
                          </button>
                          <button type="button" className="link danger" onClick={() => {
                            setActionError(null);
                            setDeleting(e);
                          }}>
                            Delete
                          </button>
                        </>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      {editing && (
        <Dialog title="Edit cash expense" onClose={() => setEditing(null)}>
          <CashForm categories={categories.data} entry={editing} submitLabel="Save changes"
            onCancel={() => setEditing(null)}
            onSaved={(entry) => {
              setEditing(null);
              changed(`Changes saved. Category: ${entry.category_name} `
                + `(${methodNote(entry.category_method, entry.category_confidence)}).`);
            }} />
        </Dialog>
      )}
      {deleting && (
        <Dialog title="Delete this expense?" onClose={() => setDeleting(null)}>
          <p>{deleting.description} · {formatRupees(deleting.amount_paise)}</p>
          <ErrorNotice error={actionError} />
          <div className="row row-end">
            <button type="button" className="secondary" onClick={() => setDeleting(null)}>
              Keep it
            </button>
            <button type="button" className="destructive" disabled={busy} onClick={remove}>
              Delete
            </button>
          </div>
        </Dialog>
      )}
    </>
  );
}

/** Used both to add a new entry and, when `entry` is given, to edit one. */
function CashForm({ categories, entry, submitLabel, inline, onSaved, onCancel }) {
  const blank = { amount: "", description: "", date: todayIndia(), categoryId: null };
  const [form, setForm] = useState(entry ? {
    amount: toRupeeInput(entry.amount_paise), description: entry.description,
    date: entry.spent_on, categoryId: entry.category_id,
  } : blank);
  const [error, setError] = useState(null);
  const [overBudget, setOverBudget] = useState(null);
  const [busy, setBusy] = useState(false);
  const set = (name) => (e) => setForm({ ...form, [name]: e.target.value });

  /** Only the changed fields are sent when editing. */
  function body() {
    const all = {
      amount_paise: parseRupees(form.amount),
      description: form.description.trim(),
      spent_on: form.date,
      category_id: form.categoryId,
    };
    if (!entry) return all;
    const before = {
      amount_paise: entry.amount_paise, description: entry.description,
      spent_on: entry.spent_on, category_id: entry.category_id,
    };
    return Object.fromEntries(Object.entries(all).filter(([k, v]) => v !== before[k]));
  }

  async function save(budgetIncreases = []) {
    setBusy(true);
    setError(null);
    try {
      const result = await api(entry ? `/cash-expenses/${entry.reference}` : "/cash-expenses", {
        method: entry ? "PATCH" : "POST",
        body: { ...body(), budget_increases: budgetIncreases },
      });
      setOverBudget(null);
      if (!entry) setForm(blank);
      onSaved(result);
    } catch (e) {
      if (e.code === "BUDGET_EXCEEDED") {
        setOverBudget(e.details.budgets);
      } else {
        setOverBudget(null);
        setError(e.outcomeUnknown
          ? { message: `${e.message} Check the list before adding it again.` } : e);
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <form className={inline ? "form-row" : ""} onSubmit={(e) => {
        e.preventDefault();
        if (!parseRupees(form.amount)) setError({ message: "Enter an amount such as 120" });
        else if (!form.description.trim()) setError({ message: "Enter a description" });
        else save();
      }}>
        <Field label="Amount (₹)">
          <input required inputMode="decimal" value={form.amount} onChange={set("amount")} />
        </Field>
        <Field label="Description">
          <input required maxLength={140} placeholder="lunch, auto fare…"
            value={form.description} onChange={set("description")} />
        </Field>
        <Field label="Date">
          <input type="date" required min="2000-01-01" max={todayIndia()} value={form.date}
            onChange={set("date")} />
        </Field>
        <Field label="Category">
          <CategorySelect categories={categories} value={form.categoryId}
            emptyLabel={entry ? null : "Detect automatically"}
            onChange={(categoryId) => setForm({ ...form, categoryId })} />
        </Field>
        <div className="row row-end">
          {onCancel && (
            <button type="button" className="secondary" onClick={onCancel}>Cancel</button>
          )}
          <button type="submit" disabled={busy}>{submitLabel}</button>
        </div>
      </form>
      <ErrorNotice error={error} />
      {overBudget && (
        <BudgetDialog key={JSON.stringify(overBudget)} budgets={overBudget} busy={busy}
          approveLabel="Increase limit and save"
          onCancel={() => setOverBudget(null)} onApprove={save} />
      )}
    </>
  );
}
