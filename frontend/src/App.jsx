import { createContext, useCallback, useContext, useEffect, useState } from "react";
import { Navigate, NavLink, Route, Routes, useNavigate } from "react-router-dom";

import { NotificationsProvider, useNotifications } from "./components/notifications.jsx";
import { ErrorNotice } from "./components/ui.jsx";
import { api, session, setSignedOutHandler } from "./lib/api.js";
import Accounts from "./pages/Accounts.jsx";
import Budgets from "./pages/Budgets.jsx";
import Dashboard from "./pages/Dashboard.jsx";
import Expenses from "./pages/Expenses.jsx";
import History from "./pages/History.jsx";
import Insights from "./pages/Insights.jsx";
import Login from "./pages/Login.jsx";
import Notifications from "./pages/Notifications.jsx";
import Pay from "./pages/Pay.jsx";
import Register from "./pages/Register.jsx";

const Auth = createContext(null);
export const useAuth = () => useContext(Auth);

export default function App() {
  const [user, setUser] = useState(null);
  const [checking, setChecking] = useState(Boolean(session.get()));
  const [error, setError] = useState(null);
  const navigate = useNavigate();

  const refreshUser = useCallback(async () => setUser(await api("/me")), []);

  const signIn = useCallback(async (email, password) => {
    const { access_token: token } = await api("/auth/login", {
      method: "POST", form: { username: email, password },
    });
    session.set(token);
    await refreshUser();
    navigate("/");
  }, [navigate, refreshUser]);

  const signOut = useCallback(() => {
    session.clear();
    setUser(null);
    navigate("/login");
  }, [navigate]);

  useEffect(() => {
    setSignedOutHandler(() => {
      setUser(null);
      navigate("/login");
    });
  }, [navigate]);

  // After a page reload the token is still there: ask who it belongs to.
  const restore = useCallback(() => {
    if (!session.get()) return;
    setChecking(true);
    setError(null);
    refreshUser().catch(setError).finally(() => setChecking(false));
  }, [refreshUser]);
  useEffect(restore, [restore]);

  if (checking) return <p className="page-message">Loading…</p>;
  if (!user && session.get() && error) {
    return (
      <div className="page-message">
        <ErrorNotice error={error} />
        <button type="button" onClick={restore}>Try again</button>
      </div>
    );
  }

  return (
    <Auth.Provider value={{ user, signIn, signOut, refreshUser }}>
      {user ? (
        <NotificationsProvider key={user.id}>
          <Shell />
        </NotificationsProvider>
      ) : (
        <Routes>
          <Route path="/login" element={<Login />} />
          <Route path="/register" element={<Register />} />
          <Route path="*" element={<Navigate to="/login" replace />} />
        </Routes>
      )}
    </Auth.Provider>
  );
}

const PAGES = [
  ["/", "Dashboard", <Dashboard />],
  ["/pay", "Pay", <Pay />],
  ["/expenses", "Expenses", <Expenses />],
  ["/budgets", "Budgets", <Budgets />],
  ["/insights", "Insights", <Insights />],
  ["/history", "History", <History />],
  ["/accounts", "Accounts", <Accounts />],
  ["/notifications", "Notifications", <Notifications />],
];

function Shell() {
  const { user, signOut } = useAuth();
  const { unread } = useNotifications();

  return (
    <>
      <header className="topbar">
        <div className="topbar-row">
          <span className="brand">PayTrack</span>
          <span className="chip">Simulated money · no real payments</span>
          <span className="spacer" />
          <span className="who">{user.full_name} · {user.phone}</span>
          <button type="button" className="secondary small" onClick={signOut}>Log out</button>
        </div>
        <nav aria-label="Main">
          {PAGES.map(([path, name]) => (
            <NavLink key={path} to={path} end={path === "/"}>
              {name}
              {path === "/notifications" && unread > 0 && (
                <span className="count" aria-label={`${unread} unread`}>{unread}</span>
              )}
            </NavLink>
          ))}
        </nav>
      </header>
      <main>
        <Routes>
          {PAGES.map(([path, , page]) => <Route key={path} path={path} element={page} />)}
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </main>
    </>
  );
}
