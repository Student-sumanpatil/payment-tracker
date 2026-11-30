import { useEffect, useState } from "react";

import { icon, tone, useNotifications } from "../components/notifications.jsx";
import { Card, ErrorNotice } from "../components/ui.jsx";
import { api } from "../lib/api.js";
import { formatDateTime } from "../lib/dates.js";
import { useLoad } from "../lib/hooks.js";

export default function Notifications() {
  const { latestId, unread, refresh } = useNotifications();
  const list = useLoad(() => api("/notifications?limit=50"), [latestId, unread]);
  const [error, setError] = useState(null);
  useEffect(() => {
    refresh(); // bring the badge up to date with the list
  }, [refresh]);

  async function run(path, method) {
    setError(null);
    try {
      await api(path, { method });
      list.reload();
      await refresh();
    } catch (e) {
      setError(e);
    }
  }

  const items = list.data?.items ?? [];

  return (
    <>
      <div className="page-head">
        <h1>Notifications</h1>
        <button type="button" className="secondary" disabled={!list.data?.unread_count}
          onClick={() => run(`/notifications/read-all?up_to=${items[0].id}`, "POST")}>
          Mark all as read
        </button>
      </div>
      <Card>
        <ErrorNotice error={list.error || error} />
        {!list.data && list.loading && <p className="muted">Loading…</p>}
        {list.data && items.length === 0 && <p className="empty">Nothing yet.</p>}
        <ul className="notifications">
          {items.map((n) => (
            <li key={n.id} className={n.read_at ? "read" : "unread"}>
              <span className={`dot dot-${tone(n.type)}`} aria-hidden="true">{icon(n.type)}</span>
              <div>
                <div>{n.message}</div>
                <div className="hint">
                  {formatDateTime(n.created_at)}{!n.read_at && " · New"}
                </div>
              </div>
              {!n.read_at && (
                <button type="button" className="link"
                  onClick={() => run(`/notifications/${n.id}/read`, "PATCH")}>
                  Mark read
                </button>
              )}
            </li>
          ))}
        </ul>
      </Card>
    </>
  );
}
