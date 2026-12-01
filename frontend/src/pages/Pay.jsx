// Send money: 1) details  2) check and enter PIN  3) watch the status.
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";

import { useAuth } from "../App.jsx";
import BudgetDialog from "../components/BudgetDialog.jsx";
import { useNotifications } from "../components/notifications.jsx";
import {
  Card, CategorySelect, ErrorNotice, failureText, Field, Notice, StatusBadge,
} from "../components/ui.jsx";
import { api } from "../lib/api.js";
import { quoteHint } from "../lib/categories.js";
import { useIdempotencyKey, useLoad } from "../lib/hooks.js";
import { formatRupees, parseRupees } from "../lib/money.js";

// categoryId is the user's own choice; null means "use the suggestion". It is kept
// here so that Back + Continue rebuilds exactly the same request.
const EMPTY = { phone: "", amount: "", accountId: "", description: "", categoryId: null };

export default function Pay() {
  const { user } = useAuth();
  const [form, setForm] = useState(EMPTY);
  const [quote, setQuote] = useState(null);
  const [payment, setPayment] = useState(null);
  const [cancelled, setCancelled] = useState(false);
  const [unsure, setUnsure] = useState(false); // an attempt may or may not be saved
  // Lives here, so going back and confirming the same details reuses the key.
  const idempotency = useIdempotencyKey();
  const lists = useLoad(async () => {
    const [accounts, merchants, categories] = await Promise.all([
      api("/accounts"), api("/merchants"), api("/categories"),
    ]);
    return { accounts, merchants, categories };
  }, [payment?.status]);

  if (payment) {
    return (
      <Status payment={payment} onChange={setPayment}
        onAgain={() => {
          setPayment(null);
          setQuote(null);
          setForm(EMPTY);
        }} />
    );
  }

  return (
    <>
      <div className="page-head"><h1>Send money</h1></div>
      {!user.has_pin && (
        <Notice kind="warning">
          Set a payment PIN first on the <Link to="/accounts">Accounts</Link> page.
        </Notice>
      )}
      {cancelled && <Notice>Payment cancelled. Nothing was charged.</Notice>}
      {unsure && (
        <Notice kind="warning">
          We do not know whether the last payment was saved. Sending exactly the same payment
          again is safe: it cannot pay twice. Check <Link to="/history">History</Link> before
          you change anything.
        </Notice>
      )}
      <ErrorNotice error={lists.error} />
      {lists.data && !quote && (
        <Details form={form} setForm={setForm} {...lists.data}
          onQuote={(q) => {
            setCancelled(false);
            setQuote(q);
          }} />
      )}
      {lists.data && quote && (
        <Confirm quote={quote} {...lists.data} idempotency={idempotency}
          categoryId={form.categoryId}
          onCategory={(categoryId) => setForm({ ...form, categoryId })}
          unsure={unsure} onUnsure={setUnsure}
          onBack={() => setQuote(null)}
          onCancel={() => {
            setQuote(null);
            setCancelled(true);
          }}
          onSaved={(saved) => {
            setUnsure(false);
            setPayment(saved);
          }} />
      )}
    </>
  );
}

function Details({ form, setForm, accounts, merchants, onQuote }) {
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const set = (name) => (e) => setForm({
    ...form,
    [name]: e.target.value,
    // A new receiver or note gets a new suggestion.
    ...(name === "phone" || name === "description" ? { categoryId: null } : {}),
  });
  const amount = parseRupees(form.amount);

  async function submit(event) {
    event.preventDefault();
    if (!amount) {
      setError({ message: "Enter an amount such as 250 or 99.50" });
      return;
    }
    setBusy(true);
    setError(null);
    const request = {
      recipient_phone: form.phone,
      amount_paise: amount,
      account_id: form.accountId ? Number(form.accountId) : null,
      description: form.description.trim() || null,
    };
    try {
      const preview = await api("/payments/quote", { method: "POST", body: request });
      onQuote({ ...preview, request });
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="grid">
      <Card title="1. Details">
        <form onSubmit={submit}>
          <Field label="Pay a demo shop"
            hint={merchants.length ? null : "No shops yet: run  python -m app.seed"}>
            <select value={merchants.some((m) => m.phone === form.phone) ? form.phone : ""}
              onChange={set("phone")}>
              <option value="">Someone else (type the number)</option>
              {merchants.map((m) => <option key={m.phone} value={m.phone}>{m.full_name}</option>)}
            </select>
          </Field>
          <Field label="Mobile number of the receiver">
            <input required inputMode="numeric" pattern="[6-9][0-9]{9}" maxLength={10}
              value={form.phone} onChange={set("phone")} />
          </Field>
          <Field label="Amount (₹)">
            <input required inputMode="decimal" value={form.amount} onChange={set("amount")} />
          </Field>
          <Field label="Pay from">
            <select value={form.accountId} onChange={set("accountId")}>
              <option value="">Primary account</option>
              {accounts.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.nickname} ({formatRupees(a.available_paise)} available)
                </option>
              ))}
            </select>
          </Field>
          <Field label="Note (optional)" hint="Helps to pick the category">
            <input maxLength={140} value={form.description} onChange={set("description")} />
          </Field>
          <ErrorNotice error={error} />
          <button type="submit" disabled={busy}>Continue</button>
        </form>
      </Card>
      <Card title="Demo bank rules">
        <p>The simulated bank decides by the last two digits of the amount:</p>
        <dl className="facts">
          <dt>ends in .13</dt><dd>Declined</dd>
          <dt>ends in .17</dt><dd>Slow: pending for about 30 seconds, then success</dd>
          <dt>ends in .19</dt><dd>No answer: fails after about 2 minutes</dd>
          <dt>anything else</dt><dd>Success after a few seconds</dd>
        </dl>
      </Card>
    </div>
  );
}

function Confirm({
  quote, accounts, categories, idempotency, categoryId, onCategory, unsure, onUnsure,
  onBack, onCancel, onSaved,
}) {
  const [pin, setPin] = useState("");
  const [error, setError] = useState(null);
  const [overBudget, setOverBudget] = useState(null);
  const [busy, setBusy] = useState(false);
  const account = accounts.find((a) => a.id === quote.from_account_id);

  async function pay(budgetIncreases = []) {
    setBusy(true);
    setError(null);
    const request = { ...quote.request, category_id: categoryId };
    try {
      const { payment } = await api("/payments", {
        method: "POST",
        headers: { "Idempotency-Key": idempotency.keyFor(request) },
        body: { ...request, pin, budget_increases: budgetIncreases },
      });
      idempotency.done(); // saved: the next payment is a new one
      onSaved(payment);
    } catch (e) {
      if (e.code === "BUDGET_EXCEEDED") {
        onUnsure(false); // the server checked: nothing was saved for this request
        setOverBudget(e.details.budgets);
      } else {
        setError(e);
        setOverBudget(null);
        if (e.code === "WRONG_PIN") setPin("");
        if (e.outcomeUnknown) onUnsure(true);
      }
      setBusy(false);
    }
  }

  return (
    <Card title="2. Check and confirm" className="narrow">
      <p className="confirm-amount">{formatRupees(quote.amount_paise)}</p>
      <dl className="facts">
        <dt>To</dt><dd><strong>{quote.recipient_name}</strong> · {quote.request.recipient_phone}</dd>
        <dt>From</dt>
        <dd>{account?.nickname} ({formatRupees(quote.available_paise)} available)</dd>
        {quote.request.description && (<><dt>Note</dt><dd>{quote.request.description}</dd></>)}
      </dl>
      {!quote.sufficient_funds && (
        <Notice kind="warning">
          Not enough balance. If you continue, a failed transaction will be recorded.
        </Notice>
      )}
      {quote.budgets_exceeded.length > 0 && categoryId === null && (
        <Notice kind="warning">
          This is more than your {quote.budgets_exceeded.map((b) => b.name).join(" and ")} budget
          allows. You will be asked to cancel or raise the limit.
        </Notice>
      )}
      <form onSubmit={(e) => {
        e.preventDefault();
        pay();
      }}>
        <Field label="Category"
          hint={categoryId === null
            ? quoteHint(quote.category_method, quote.category_confidence)
            : "Your choice will be remembered next time."}>
          {/* After an unknown outcome the request should stay exactly the same. */}
          <CategorySelect categories={categories} disabled={unsure || busy}
            value={categoryId ?? quote.category_id}
            onChange={(id) => onCategory(id === quote.category_id ? null : id)} />
        </Field>
        <Field label="Payment PIN">
          <input type="password" inputMode="numeric" autoComplete="off" required
            pattern="[0-9]{4}|[0-9]{6}" maxLength={6} value={pin}
            onChange={(e) => setPin(e.target.value)} />
        </Field>
        <ErrorNotice error={error} />
        <div className="row row-end">
          <button type="button" className="secondary" onClick={onBack} disabled={busy}>Back</button>
          <button type="submit" disabled={busy}>
            Pay {formatRupees(quote.amount_paise)}
          </button>
        </div>
      </form>
      {overBudget && (
        <BudgetDialog key={JSON.stringify(overBudget)} budgets={overBudget} busy={busy}
          approveLabel="Increase limit and pay"
          onCancel={onCancel} onApprove={pay} />
      )}
    </Card>
  );
}

function Status({ payment, onChange, onAgain }) {
  const { refresh } = useNotifications();
  const [slow, setSlow] = useState(false);
  const pending = payment.status === "PENDING";

  // Ask for the status every two seconds until it is final.
  useEffect(() => {
    if (!pending) {
      refresh();
      return undefined;
    }
    let stopped = false;
    let timer;
    const check = async () => {
      try {
        const latest = await api(`/payments/${payment.txn_ref}`);
        if (!stopped && latest.status !== "PENDING") onChange(latest);
      } catch {
        // try again on the next turn
      }
      if (!stopped) timer = setTimeout(check, 2000);
    };
    timer = setTimeout(check, 2000);
    const warn = setTimeout(() => setSlow(true), 45_000);
    return () => {
      stopped = true;
      clearTimeout(timer);
      clearTimeout(warn);
    };
  }, [payment.txn_ref, pending, onChange, refresh]);

  const title = { PENDING: "Processing payment", SUCCESS: "Payment successful",
    FAILED: "Payment failed" }[payment.status];

  return (
    <Card title={title} className="narrow">
      <div aria-live="polite">
        <p className="confirm-amount">{formatRupees(payment.amount_paise)}</p>
        <p><StatusBadge status={payment.status} /></p>
        <dl className="facts">
          <dt>Transaction ID</dt><dd><code data-testid="txn-ref">{payment.txn_ref}</code></dd>
          <dt>To</dt><dd>{payment.counterparty_name}</dd>
          <dt>Category</dt><dd>{payment.category_name}</dd>
          {payment.failure_reason
            && (<><dt>Reason</dt><dd>{failureText(payment.failure_reason)}</dd></>)}
        </dl>
        {pending && <p className="muted">The money is held. The bank is answering…</p>}
        {pending && slow && (
          <Notice kind="warning">
            Still pending. Is the worker running? <code>python -m app.worker</code>
          </Notice>
        )}
      </div>
      <div className="row row-end">
        <Link className="button secondary" to="/history">View history</Link>
        <button type="button" onClick={onAgain}>New payment</button>
      </div>
    </Card>
  );
}
