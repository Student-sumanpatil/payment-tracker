import { useState } from "react";

import { useAuth } from "../App.jsx";
import { useNotifications } from "../components/notifications.jsx";
import { Card, ErrorNotice, Field, Notice } from "../components/ui.jsx";
import { api } from "../lib/api.js";
import { useIdempotencyKey, useLoad } from "../lib/hooks.js";
import { formatRupees, parseRupees } from "../lib/money.js";

export default function Accounts() {
  const { latestId, refresh } = useNotifications();
  const accounts = useLoad(() => api("/accounts"), [latestId]);
  const [error, setError] = useState(null);
  const changed = () => {
    accounts.reload();
    refresh();
  };

  async function makePrimary(id) {
    setError(null);
    try {
      await api(`/accounts/${id}`, { method: "PATCH", body: { is_primary: true } });
      changed();
    } catch (e) {
      setError(e);
    }
  }

  return (
    <>
      <div className="page-head"><h1>Accounts</h1></div>
      <ErrorNotice error={accounts.error || error} />
      <div className="tiles">
        {accounts.data?.map((a) => (
          <section key={a.id} className="card">
            <header className="card-head">
              <h2>{a.nickname}</h2>
              {a.is_primary ? <span className="chip">Primary</span> : (
                <button type="button" className="link" onClick={() => makePrimary(a.id)}>
                  Make primary
                </button>
              )}
            </header>
            <p className="hint">
              {a.type === "SAVINGS" ? `${a.bank_name} · ${a.masked_number}` : "Wallet"}
            </p>
            <p className="tile-value">{formatRupees(a.available_paise)}</p>
            <p className="hint">
              Available · total {formatRupees(a.balance_paise)}
              {a.held_paise > 0 && ` · held ${formatRupees(a.held_paise)}`}
            </p>
            <TopUp account={a} onSaved={changed} />
          </section>
        ))}
      </div>
      <div className="grid">
        <Card title="Add a simulated account"><NewAccount onSaved={changed} /></Card>
        <PinCard />
      </div>
    </>
  );
}

function TopUp({ account, onSaved }) {
  const [amount, setAmount] = useState("");
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const idempotency = useIdempotencyKey();

  async function submit(event) {
    event.preventDefault();
    const paise = parseRupees(amount);
    if (!paise) {
      setError({ message: "Enter an amount such as 1000" });
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await api(`/accounts/${account.id}/topup`, {
        method: "POST",
        headers: { "Idempotency-Key": idempotency.keyFor({ id: account.id, paise }) },
        body: { amount_paise: paise },
      });
      idempotency.done();
      setAmount("");
      onSaved();
    } catch (e) {
      setError(e.outcomeUnknown
        ? { message: `${e.message} Press Add money again: it cannot add it twice.` } : e);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit}>
      <div className="row">
        <input aria-label={`Amount to add to ${account.nickname}, in rupees`} required
          inputMode="decimal" placeholder="Amount (₹)" value={amount}
          onChange={(e) => setAmount(e.target.value)} />
        <button type="submit" disabled={busy}>Add money</button>
      </div>
      <ErrorNotice error={error} />
    </form>
  );
}

function NewAccount({ onSaved }) {
  const blank = { type: "SAVINGS", nickname: "", bank_name: "Demo Bank" };
  const [form, setForm] = useState(blank);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const set = (name) => (e) => setForm({ ...form, [name]: e.target.value });

  async function submit(event) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const { bank_name: bank, ...rest } = form;
      await api("/accounts", {
        method: "POST", body: form.type === "SAVINGS" ? { ...rest, bank_name: bank } : rest,
      });
      setForm(blank);
      onSaved();
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit}>
      <Field label="Type">
        <select value={form.type} onChange={set("type")}>
          <option value="SAVINGS">Savings account</option>
          <option value="WALLET">Wallet</option>
        </select>
      </Field>
      <Field label="Nickname">
        <input required maxLength={50} value={form.nickname} onChange={set("nickname")} />
      </Field>
      {form.type === "SAVINGS" && (
        <Field label="Bank name" hint="Made up. The account number is generated for you.">
          <input required maxLength={80} value={form.bank_name} onChange={set("bank_name")} />
        </Field>
      )}
      <ErrorNotice error={error} />
      <button type="submit" disabled={busy}>Add account</button>
    </form>
  );
}

function PinCard() {
  const { user, refreshUser } = useAuth();
  const [pin, setPin] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState(null);
  const [saved, setSaved] = useState(false);
  const [busy, setBusy] = useState(false);

  async function submit(event) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    setSaved(false);
    try {
      await api("/me/pin", { method: "PUT", body: { pin, password } });
      setPin("");
      setPassword("");
      setSaved(true);
      await refreshUser();
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card title={user.has_pin ? "Change payment PIN" : "Set payment PIN"}>
      <form onSubmit={submit}>
        <Field label="New PIN" hint="4 or 6 digits. Do not use a real bank PIN.">
          <input type="password" inputMode="numeric" autoComplete="off" required
            pattern="[0-9]{4}|[0-9]{6}" maxLength={6} value={pin}
            onChange={(e) => setPin(e.target.value)} />
        </Field>
        <Field label="Login password">
          <input type="password" autoComplete="current-password" required value={password}
            onChange={(e) => setPassword(e.target.value)} />
        </Field>
        <ErrorNotice error={error} />
        {saved && <Notice kind="good">PIN saved.</Notice>}
        <button type="submit" disabled={busy}>Save PIN</button>
      </form>
    </Card>
  );
}
