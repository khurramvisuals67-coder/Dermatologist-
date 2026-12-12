"use client";
import { useState } from "react";
import { useRouter } from "next/navigation";
import { api, setToken } from "../../lib/api";

export default function Login() {
  const r = useRouter(); const [u, setU] = useState("doctor"); const [p, setP] = useState(""); const [err, setErr] = useState(""); const [b, setB] = useState(false);
  async function go(e) {
    e.preventDefault(); setErr(""); setB(true);
    try { const d = await api("/api/auth/login", { method: "POST", body: { username: u, password: p }, auth: false }); setToken(d.token); r.push("/dashboard"); }
    catch (e2) { setErr(e2.message); }
    setB(false);
  }
  return (
    <div className="login"><form className="card" onSubmit={go}>
      <div className="brand-mark" style={{ margin: "0 0 12px" }}>CF</div>
      <h1>Staff sign in</h1><p className="muted">Doctor / admin dashboard</p>
      {err && <div className="alert err">{err}</div>}
      <div className="field"><label>Username</label><input value={u} onChange={(e) => setU(e.target.value)} autoComplete="username" /></div>
      <div className="field"><label>Password</label><input type="password" value={p} onChange={(e) => setP(e.target.value)} autoComplete="current-password" autoFocus /></div>
      <button className="btn primary" style={{ width: "100%" }} disabled={b || !p}>Sign in</button>
      <p className="tiny muted" style={{ marginTop: 14 }}>Local test login from the backend .env (STAFF_USERNAME / STAFF_PASSWORD). Production should use Supabase Auth.</p>
    </form></div>
  );
}
