import { useEffect, useRef, useState } from "react";

import { useNotifications } from "../components/notifications.jsx";
import {
  Card, CategorySelect, ErrorNotice, failureText, Field, SignedAmount, StatusBadge,
} from "../components/ui.jsx";
import { api, query } from "../lib/api.js";
import { formatDateTime } from "../lib/dates.js";
import { useLoad } from "../lib/hooks.js";
import { parseRupees } from "../lib/money.js";

const EMPTY = {
  q: "", status: "", direction: "", category: null, from: "", to: "", min: "", max: "",
};

export default function History() {
  const [form, setForm] = useState(EMPTY);       // what is typed
  const [filters, setFilters] = useState("");    // what was searched
  const [pages, setPages] = useState({ items: [], next: null });
  const [error, setError] = useState(null);
  const [formError, setFormError] = useState(null);
  const [loading, setLoading] = useState(true);
  const [version, setVersion] = useState(0);
  const current = useRef(0); // ignores answers that belong to an older search
  const { latestId } = useNotifications();
  const categories = useLoad(() => api("/categories"), []);
  const set = (name) => (e) => setForm({ ...form, [name]: e.target.value });

  // Load the first page, and reload the rows already shown when something changes.
  const shown = useRef({ filters: "", count: 0 });
  useEffect(() => {
    const request = ++current.current;
    const kept = shown.current.filters === filters ? shown.current.count : 0;
    const limit = Math.min(100, Math.max(20, kept));
    setLoading(true);
    api(`/transactions${query({ limit })}${filters}`).then(
      (page) => {
        if (request !== current.current) return;
        shown.current = { filters, count: page.items.length };
        setPages({ items: page.items, next: page.next_cursor });
        setError(null);
        setLoading(false);
      },
      (e) => {
        if (request !== current.current) return;
        setError(e);
        setLoading(false);
      },
    );
  }, [filters, latestId, version]);

  async function more() {
    const request = ++current.current;
    setLoading(true);
    try {
      const page = await api(`/transactions${query({ cursor: pages.next })}${filters}`);
      if (request !== current.current) return;
      setPages((p) => {
        const items = [...p.items, ...page.items];
        shown.current = { filters, count: items.length };
        return { items, next: page.next_cursor };
      });
    } catch (e) {
      if (request === current.current) setError(e);
    }
    if (request === current.current) setLoading(false);
  }

  function search(event) {
    event.preventDefault();
    const min = form.min ? parseRupees(form.min) : null;
    const max = form.max ? parseRupees(form.max) : null;
    if ((form.min && !min) || (form.max && !max)) {
      setFormError({ message: "Amounts must look like 250 or 99.50" });
      return;
    }
    setFormError(null);
    const text = query({ ...form, q: form.q.trim(), min, max });
    // `query` starts with "?", and these are added after "?limit=" or "?cursor=".
    setFilters(text.replace("?", "&"));
    setVersion((v) => v + 1);
  }

  return (
    <>
      <div className="page-head"><h1>Transaction history</h1></div>
      <Card>
        <form className="form-row" onSubmit={search}>
          <Field label="Search">
            <input maxLength={100} placeholder="name, note or ID" value={form.q}
              onChange={set("q")} />
          </Field>
          <Field label="Status">
            <select value={form.status} onChange={set("status")}>
              <option value="">Any</option>
              <option value="SUCCESS">Success</option>
              <option value="PENDING">Pending</option>
              <option value="FAILED">Failed</option>
            </select>
          </Field>
          <Field label="Type">
            <select value={form.direction} onChange={set("direction")}>
              <option value="">All</option>
              <option value="SENT">Sent</option>
              <option value="RECEIVED">Received</option>
              <option value="ADDED">Top-ups</option>
            </select>
          </Field>
          <Field label="Category">
            <CategorySelect categories={categories.data ?? []} value={form.category}
              emptyLabel="Any" onChange={(category) => setForm({ ...form, category })} />
          </Field>
          <Field label="From date">
            <input type="date" min="2000-01-01" value={form.from} onChange={set("from")} />
          </Field>
          <Field label="To date">
            <input type="date" min="2000-01-01" value={form.to} onChange={set("to")} />
          </Field>
          <Field label="Min (₹)">
            <input inputMode="decimal" value={form.min} onChange={set("min")} />
          </Field>
          <Field label="Max (₹)">
            <input inputMode="decimal" value={form.max} onChange={set("max")} />
          </Field>
          <div className="row row-end">
            <button type="button" className="secondary" onClick={() => {
              setForm(EMPTY);
              setFormError(null);
              setFilters("");
            }}>
              Clear
            </button>
            <button type="submit">Search</button>
          </div>
        </form>
        <ErrorNotice error={formError} />
      </Card>

      <Card busy={loading}>
        <ErrorNotice error={error || categories.error} />
        {loading && pages.items.length === 0 && <p className="muted">Loading…</p>}
        {!loading && !error && pages.items.length === 0
          && <p className="empty">No transactions match.</p>}
        {pages.items.length > 0 && (
          <div className="table-wrap">
            <table className="stacked">
              <thead>
                <tr><th>When</th><th>With</th><th>Category</th><th>Status</th>
                  <th className="num">Amount</th></tr>
              </thead>
              <tbody>
                {pages.items.map((t) => (
                  <tr key={t.txn_ref}>
                    <td className="cell-when nowrap">{formatDateTime(t.created_at)}</td>
                    <td className="cell-who">
                      <strong>{t.counterparty_name}</strong>
                      {t.type !== "TOPUP" && t.description && <div>{t.description}</div>}
                      <code className="ref">{t.txn_ref}</code>
                    </td>
                    <td className="cell-category">
                      {t.direction === "SENT" && t.status === "SUCCESS" && categories.data
                        ? (
                          <Recategorize item={t} categories={categories.data}
                            onSaved={() => setVersion((v) => v + 1)} onError={setError} />
                        )
                        : t.category_name ?? "—"}
                    </td>
                    <td className="cell-status">
                      <StatusBadge status={t.status} />
                      {t.failure_reason
                        && <div className="hint">{failureText(t.failure_reason)}</div>}
                    </td>
                    <td className="cell-amount num"><SignedAmount item={t} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {pages.next && (
          <div className="row row-center">
            <button type="button" className="secondary" disabled={loading} onClick={more}>
              Load older
            </button>
          </div>
        )}
      </Card>
    </>
  );
}

/** Correcting a category is saved at once and remembered for the next payment. */
function Recategorize({ item, categories, onSaved, onError }) {
  const [busy, setBusy] = useState(false);
  return (
    <CategorySelect categories={categories} value={item.category_id} disabled={busy}
      aria-label={`Category of payment to ${item.counterparty_name}`}
      onChange={async (categoryId) => {
        setBusy(true);
        try {
          await api(`/payments/${item.txn_ref}/category`, {
            method: "PATCH", body: { category_id: categoryId },
          });
          onSaved();
        } catch (e) {
          onError(e);
        } finally {
          setBusy(false);
        }
      }} />
  );
}
