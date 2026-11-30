// Checks for new notifications every few seconds and shows them as pop-ups.
import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";

import { api } from "../lib/api.js";

const POLL_MS = 4000;
const TOAST_MS = 6000;
const Context = createContext(null);

export const useNotifications = () => useContext(Context);

export function NotificationsProvider({ children }) {
  // latestId changes when something new happens; pages reload their data on it.
  const [state, setState] = useState({ unread: 0, latestId: 0 });
  const [toasts, setToasts] = useState([]);
  const seen = useRef(null);

  const refresh = useCallback(async () => {
    const box = await api("/notifications?limit=5");
    const newest = box.items[0]?.id ?? 0;
    if (seen.current !== null) {
      const fresh = box.items.filter((n) => n.id > seen.current).reverse();
      if (fresh.length) {
        setToasts((list) => [...list, ...fresh].slice(-4));
        setTimeout(() => setToasts((list) => list.filter((t) => !fresh.includes(t))), TOAST_MS);
      }
    }
    seen.current = Math.max(seen.current ?? 0, newest);
    setState({ unread: box.unread_count, latestId: seen.current });
  }, []);

  const refreshQuietly = useCallback(() => refresh().catch(() => {}), [refresh]);

  useEffect(() => {
    let stopped = false;
    let timer;
    const tick = async () => {
      await refreshQuietly(); // a failed check is simply tried again
      if (!stopped) timer = setTimeout(tick, POLL_MS);
    };
    tick();
    return () => {
      stopped = true;
      clearTimeout(timer);
    };
  }, [refreshQuietly]);

  return (
    <Context.Provider value={{ ...state, refresh: refreshQuietly }}>
      {children}
      <div className="toasts" aria-live="polite">
        {toasts.map((t) => (
          <div key={t.id} className={`toast toast-${tone(t.type)}`}>
            <span aria-hidden="true">{icon(t.type)}</span>
            <span>{t.message}</span>
            <button type="button" className="link" aria-label="Dismiss"
              onClick={() => setToasts((list) => list.filter((x) => x.id !== t.id))}>
              ✕
            </button>
          </div>
        ))}
      </div>
    </Context.Provider>
  );
}

export function tone(type) {
  if (type === "PAYMENT_FAILED" || type === "BUDGET_EXCEEDED") return "critical";
  if (type === "BUDGET_80" || type === "BUDGET_90") return "warning";
  return "good";
}

export const icon = (type) => ({ critical: "✕", warning: "!", good: "✓" })[tone(type)];
