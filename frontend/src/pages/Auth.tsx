import { FormEvent, useEffect, useState } from "react";
import { api, saveSession, Session } from "../api";
import { Spinner } from "../components/ui";
import { SAMPLE } from "../sample/sampleForecast";
import { Brand } from "./Landing";
import { ThemeToggle } from "../components/ui";

function MiniLine() {
  const w = 360, h = 90, d = SAMPLE.daily;
  const all = [...d.base, ...d.severe, SAMPLE.buffer];
  const lo = Math.min(...all), hi = Math.max(...all);
  const X = (i: number) => (i / 90) * w, Y = (v: number) => 6 + (1 - (v - lo) / (hi - lo)) * (h - 12);
  const path = (a: number[]) => a.map((v, i) => `${i ? "L" : "M"}${X(i).toFixed(1)},${Y(v).toFixed(1)}`).join("");
  return (
    <svg viewBox={`0 0 ${w} ${h}`} className="auth-mini" role="img" aria-label="Example balance forecast">
      <rect x="0" y={Y(SAMPLE.buffer)} width={w} height={h - Y(SAMPLE.buffer)} className="rc-danger" />
      <line x1="0" x2={w} y1={Y(SAMPLE.buffer)} y2={Y(SAMPLE.buffer)} className="rc-buffer" />
      <path d={path(d.base)} fill="none" stroke="var(--sc-base)" strokeWidth="2" />
      <path d={path(d.severe)} fill="none" stroke="var(--sc-severe)" strokeWidth="2" strokeDasharray="1.5 4" strokeLinecap="round" />
    </svg>
  );
}

export default function Auth({ onAuthed, initial = "login" }: { onAuthed: (s: Session) => void; initial?: "login" | "signup" }) {
  const [mode, setMode] = useState<"login" | "signup">(initial);
  useEffect(() => setMode(initial), [initial]);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [org, setOrg] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setErr("");
    try {
      const r = await api<Session>(mode === "login" ? "/auth/login" : "/auth/signup", {
        body: mode === "login" ? { email, password } : { email, password, org_name: org },
      });
      saveSession(r);
      onAuthed(r);
    } catch (e: any) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="auth">
      <div className="theme-fab"><ThemeToggle /></div>
      <aside className="auth-pitch">
        <a href="#/home" className="lp-home"><Brand /></a>
        <h2>Know about the cash gap while you can still do something about it.</h2>
        <ul>
          <li>Forecast the next 90 days from your own invoices</li>
          <li>See when and by how much cash falls short</li>
          <li>Compare bridge financing, with sources</li>
        </ul>
        <MiniLine />
        <a href="#/" className="sub">Back to the product page</a>
      </aside>
      <form className="auth-card stack" onSubmit={submit}>
        <div>
          <h1 style={{ fontSize: 20, fontWeight: 600, letterSpacing: "-0.02em" }}>{mode === "login" ? "Welcome back" : "Create your workspace"}</h1>
          <p className="sub" style={{ marginTop: 4 }}>
            {mode === "login" ? "See your cash runway and what to do about it." : "Spot cash shortages weeks ahead and find ways to bridge them."}
          </p>
        </div>
        {mode === "signup" && (
          <div className="field">
            <label htmlFor="org">Business name</label>
            <input id="org" className="input" value={org} onChange={(e) => setOrg(e.target.value)} required autoFocus placeholder="Acme Studio Pvt Ltd" />
          </div>
        )}
        <div className="field">
          <label htmlFor="email">Email</label>
          <input id="email" className="input" type="email" value={email} onChange={(e) => setEmail(e.target.value)} required autoFocus={mode === "login"} placeholder="you@company.com" autoComplete="email" />
        </div>
        <div className="field">
          <label htmlFor="pw">Password</label>
          <input id="pw" className="input" type="password" value={password} onChange={(e) => setPassword(e.target.value)} required minLength={8} autoComplete={mode === "login" ? "current-password" : "new-password"} />
          {mode === "signup" && <span className="hint">At least 8 characters.</span>}
        </div>
        {err && <div className="callout warn" role="alert" style={{ padding: "9px 12px" }}>{err}</div>}
        <button className="btn primary" style={{ justifyContent: "center", padding: "8px 12px" }} disabled={busy}>
          {busy && <Spinner />} {mode === "login" ? "Sign in" : "Create workspace"}
        </button>
        <p className="sub" style={{ textAlign: "center" }}>
          {mode === "login" ? "New here? " : "Already have an account? "}
          <a href="#" style={{ color: "var(--aqua)" }} onClick={(e) => { e.preventDefault(); setMode(mode === "login" ? "signup" : "login"); setErr(""); }}>
            {mode === "login" ? "Create a workspace" : "Sign in"}
          </a>
        </p>
      </form>
    </div>
  );
}