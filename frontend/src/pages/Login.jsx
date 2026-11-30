import { useState } from "react";
import { Link } from "react-router-dom";

import { useAuth } from "../App.jsx";
import { ErrorNotice, Field } from "../components/ui.jsx";

export default function Login() {
  const { signIn } = useAuth();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);

  async function submit(event) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await signIn(email, password);
    } catch (e) {
      setError(e);
      setBusy(false);
    }
  }

  return (
    <main className="auth">
      <h1>PayTrack</h1>
      <p className="muted">A simulated payment and expense tracker. No real money moves.</p>
      <form className="card" onSubmit={submit}>
        <h2>Log in</h2>
        <Field label="Email">
          <input type="email" autoComplete="username" required value={email}
            onChange={(e) => setEmail(e.target.value)} />
        </Field>
        <Field label="Password">
          <input type="password" autoComplete="current-password" required value={password}
            onChange={(e) => setPassword(e.target.value)} />
        </Field>
        <ErrorNotice error={error} />
        <button type="submit" disabled={busy}>Log in</button>
        <p>New here? <Link to="/register">Create an account</Link></p>
      </form>
    </main>
  );
}
