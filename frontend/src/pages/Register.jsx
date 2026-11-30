import { useState } from "react";
import { Link } from "react-router-dom";

import { useAuth } from "../App.jsx";
import { ErrorNotice, Field } from "../components/ui.jsx";
import { api } from "../lib/api.js";

export default function Register() {
  const { signIn } = useAuth();
  const [form, setForm] = useState({ full_name: "", email: "", phone: "", password: "" });
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const set = (name) => (e) => setForm({ ...form, [name]: e.target.value });

  async function submit(event) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api("/auth/register", { method: "POST", body: form });
      await signIn(form.email, form.password);
    } catch (e) {
      setError(e);
      setBusy(false);
    }
  }

  return (
    <main className="auth">
      <h1>PayTrack</h1>
      <p className="muted">Use made-up details. This is a demo, not a bank.</p>
      <form className="card" onSubmit={submit}>
        <h2>Create an account</h2>
        <Field label="Full name">
          <input required maxLength={100} autoComplete="name" value={form.full_name}
            onChange={set("full_name")} />
        </Field>
        <Field label="Email">
          <input type="email" required autoComplete="username" value={form.email}
            onChange={set("email")} />
        </Field>
        <Field label="Mobile number" hint="10 digits starting with 6, 7, 8 or 9">
          <input required inputMode="numeric" pattern="[6-9][0-9]{9}" maxLength={10}
            value={form.phone} onChange={set("phone")} />
        </Field>
        <Field label="Password" hint="At least 8 characters">
          <input type="password" required minLength={8} maxLength={128}
            autoComplete="new-password" value={form.password} onChange={set("password")} />
        </Field>
        <ErrorNotice error={error} />
        <button type="submit" disabled={busy}>Create account</button>
        <p>Already registered? <Link to="/login">Log in</Link></p>
      </form>
    </main>
  );
}
