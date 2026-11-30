// Small building blocks shared by the pages.
import { useEffect, useRef } from "react";

import { formatRupees } from "../lib/money.js";

export function Card({ title, actions, children, className = "", busy = false }) {
  return (
    <section className={`card ${busy ? "is-loading" : ""} ${className}`}>
      {(title || actions) && (
        <header className="card-head">
          {title && <h2>{title}</h2>}
          {actions}
        </header>
      )}
      {children}
    </section>
  );
}

export function Field({ label, hint, children }) {
  return (
    <label className="field">
      <span className="field-label">{label}</span>
      {children}
      {hint && <span className="hint">{hint}</span>}
    </label>
  );
}

export function Notice({ kind = "info", children }) {
  if (!children) return null;
  const icon = { info: "ℹ", good: "✓", warning: "!", error: "✕" }[kind];
  return (
    <div className={`notice notice-${kind}`} role={kind === "error" ? "alert" : "status"}>
      <span className="notice-icon" aria-hidden="true">{icon}</span>
      <div>{children}</div>
    </div>
  );
}

export function ErrorNotice({ error }) {
  return error ? <Notice kind="error">{error.message}</Notice> : null;
}

const STATUS = {
  SUCCESS: ["✓", "Success"],
  PENDING: ["…", "Pending"],
  FAILED: ["✕", "Failed"],
};

export function StatusBadge({ status }) {
  const [icon, label] = STATUS[status];
  return (
    <span className={`badge badge-${status.toLowerCase()}`}>
      <span className="badge-icon" aria-hidden="true">{icon}</span>
      {label}
    </span>
  );
}

const REASONS = {
  INSUFFICIENT_FUNDS: "Not enough balance",
  BANK_DECLINED: "Declined by the simulated bank",
  TIMEOUT: "No answer in time, so the held money was released",
};

export const failureText = (reason) => REASONS[reason] ?? reason;

/** The amount of a history row: signed only if the money really moved. */
export function SignedAmount({ item }) {
  if (item.status !== "SUCCESS") {
    return <span className="amount muted">{formatRupees(item.amount_paise)}</span>;
  }
  const incoming = item.direction !== "SENT";
  return (
    <span className={`amount ${incoming ? "amount-in" : ""}`}>
      {incoming ? "+" : "−"}
      {formatRupees(item.amount_paise)}
    </span>
  );
}

export function CategorySelect({ categories, value, onChange, emptyLabel, ...props }) {
  return (
    <select value={value ?? ""} {...props}
      onChange={(e) => onChange(e.target.value ? Number(e.target.value) : null)}>
      {emptyLabel && <option value="">{emptyLabel}</option>}
      {categories.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
    </select>
  );
}

/** A real <dialog>: it keeps keyboard focus inside and closes with Escape. */
export function Dialog({ title, onClose, children }) {
  const ref = useRef(null);
  useEffect(() => {
    const dialog = ref.current;
    if (!dialog.open) dialog.showModal();
    return () => dialog.close();
  }, []);
  return (
    <dialog ref={ref} aria-label={title}
      onCancel={(e) => {
        e.preventDefault();
        onClose();
      }}
      onClose={() => {
        // The browser can close a dialog without asking (Escape pressed twice).
        if (ref.current && !ref.current.open) onClose();
      }}>
      <h2>{title}</h2>
      {children}
    </dialog>
  );
}
