import { subscribeActivity } from "../api";
import { createContext, ReactNode, useCallback, useContext, useEffect, useRef, useState } from "react";

/* ---------- icons (inline, 16px, stroke) */
const paths: Record<string, string> = {
  overview: "M3 13l4-5 3 3 5-7M3 17h14",
  data: "M4 6c0-1.1 2.7-2 6-2s6 .9 6 2-2.7 2-6 2-6-.9-6-2zm0 0v4c0 1.1 2.7 2 6 2s6-.9 6-2V6m-12 4v4c0 1.1 2.7 2 6 2s6-.9 6-2v-4",
  obligations: "M5 4h10v13l-2-1.3-1.5 1.3L10 15.7 8.5 17 7 15.7 5 17V4zm2.5 4h5m-5 3h5",
  financing: "M10 3v14m3-11.2c-.6-.9-1.7-1.3-3-1.3-1.7 0-3 .8-3 2.1 0 3 6 1.5 6 4.4 0 1.3-1.3 2.1-3 2.1-1.4 0-2.5-.5-3.1-1.4",
  approvals: "M4 10.5l3.5 3.5L16 5.5",
  sun: "M10 6.5a3.5 3.5 0 100 7 3.5 3.5 0 000-7zM10 2v2m0 12v2M2 10h2m12 0h2M4.3 4.3l1.4 1.4m8.6 8.6l1.4 1.4m0-11.4l-1.4 1.4M5.7 14.3l-1.4 1.4",
  moon: "M16 11.5A6.5 6.5 0 018.5 4 6.5 6.5 0 1016 11.5z",
  logout: "M8 4H5a1 1 0 00-1 1v10a1 1 0 001 1h3m5-3l3-3-3-3m3 3H8",
  plus: "M10 4v12M4 10h12",
  upload: "M10 13V4m0 0L6.5 7.5M10 4l3.5 3.5M4 14v1.5A1.5 1.5 0 005.5 17h9a1.5 1.5 0 001.5-1.5V14",
  download: "M10 4v9m0 0L6.5 9.5M10 13l3.5-3.5M4 14v1.5A1.5 1.5 0 005.5 17h9a1.5 1.5 0 001.5-1.5V14",
  refresh: "M16 10a6 6 0 11-1.8-4.3M16 4v3.5h-3.5",
  link: "M8.5 11.5l3-3M7 9L5.2 10.8a2.5 2.5 0 003.5 3.5L10.5 12.5M13 11l1.8-1.8a2.5 2.5 0 00-3.5-3.5L9.5 7.5",
  alert: "M10 3l7.5 13h-15L10 3zm0 5.5v3.5m0 2.2v.1",
  check: "M4 10.5l3.5 3.5L16 5.5",
  x: "M5 5l10 10M15 5L5 15",
  mail: "M3.5 5.5h13v9h-13zM3.5 6l6.5 5 6.5-5",
  sparkle: "M10 3l1.6 4.4L16 9l-4.4 1.6L10 15l-1.6-4.4L4 9l4.4-1.6L10 3z",
  external: "M8 5H5.5A1.5 1.5 0 004 6.5v8A1.5 1.5 0 005.5 16h8a1.5 1.5 0 001.5-1.5V12m-4-8h5v5m0-5L9 11",
  trash: "M5 6h10M8 6V4h4v2m-6 0l.6 10h6.8L14 6",
  file: "M6 3h5l4 4v10H6V3zm5 0v4h4",
};
export function Icon({ name, size = 16 }: { name: string; size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
      <path d={paths[name] || ""} />
    </svg>
  );
}

/* ---------- small pieces */
export type Tone = "aqua" | "mint" | "peach" | "sky" | "rose" | "butter" | "";
export function Chip({ tone = "", children }: { tone?: Tone; children: ReactNode }) {
  return <span className={`chip ${tone}`}>{children}</span>;
}
export function Spinner() {
  return <span className="spin" role="status" aria-label="Loading" />;
}
export function Skeleton({ h = 16, w = "100%" }: { h?: number; w?: number | string }) {
  return <div className="skel" style={{ height: h, width: w }} />;
}
export function Empty({ title, children, action }: { title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="empty">
      <h3>{title}</h3>
      <div style={{ maxWidth: 420, margin: "0 auto" }}>{children}</div>
      {action && <div style={{ marginTop: 16 }}>{action}</div>}
    </div>
  );
}
export function Toggle({ on, onChange, label }: { on: boolean; onChange: (v: boolean) => void; label: string }) {
  return <button type="button" role="switch" aria-checked={on} aria-label={label} className={`toggle ${on ? "on" : ""}`} onClick={() => onChange(!on)} />;
}
export function Seg<T extends string | number>({ value, options, onChange }: { value: T; options: { value: T; label: string }[]; onChange: (v: T) => void }) {
  return (
    <div className="seg" role="tablist">
      {options.map((o) => (
        <button key={String(o.value)} className={o.value === value ? "on" : ""} onClick={() => onChange(o.value)} role="tab" aria-selected={o.value === value}>
          {o.label}
        </button>
      ))}
    </div>
  );
}

/* ---------- toasts */
type ToastKind = "ok" | "err" | "";
type ToastItem = { id: number; msg: string; kind: ToastKind };
const ToastCtx = createContext<(msg: string, kind?: ToastKind) => void>(() => {});
export const useToast = () => useContext(ToastCtx);
export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<ToastItem[]>([]);
  const push = useCallback((msg: string, kind: ToastKind = "") => {
    const id = Date.now() + Math.random();
    setItems((x) => [...x, { id, msg, kind }]);
    setTimeout(() => setItems((x) => x.filter((t) => t.id !== id)), kind === "err" ? 7000 : 3800);
  }, []);
  return (
    <ToastCtx.Provider value={push}>
      {children}
      <div className="toasts" aria-live="polite">
        {items.map((t) => (
          <div key={t.id} className={`toast ${t.kind}`}>
            <span style={{ color: t.kind === "err" ? "var(--rose)" : "var(--mint)" }}>
              <Icon name={t.kind === "err" ? "alert" : "check"} />
            </span>
            <span>{t.msg}</span>
          </div>
        ))}
      </div>
    </ToastCtx.Provider>
  );
}

/* ---------- async helper */
export function useAsync<T>(fn: () => Promise<T>, deps: unknown[]) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [tick, setTick] = useState(0);
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    setLoading(true);
    fn()
      .then((d) => alive.current && (setData(d), setError(null)))
      .catch((e) => alive.current && setError(e?.message || "Something went wrong"))
      .finally(() => alive.current && setLoading(false));
    return () => {
      alive.current = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, tick]);
  return { data, error, loading, reload: () => setTick((t) => t + 1), setData };
}

/* ---------- activity feedback */
/** Thin bar at the very top; visible whenever any request or background job is in flight. */
export function ActivityBar() {
  const [n, setN] = useState(0);
  const [show, setShow] = useState(false);
  useEffect(() => subscribeActivity(setN), []);
  useEffect(() => {
    if (n > 0) { const t = setTimeout(() => setShow(true), 150); return () => clearTimeout(t); }
    setShow(false);
  }, [n]);
  return <div className={`activity ${show ? "on" : ""}`} role="progressbar" aria-hidden={!show} aria-label="Working"><i /></div>;
}

/** Seconds since `active` became true; resets when it turns off. */
export function useElapsed(active: boolean): number {
  const [s, setS] = useState(0);
  useEffect(() => {
    if (!active) { setS(0); return; }
    const t0 = Date.now();
    const id = setInterval(() => setS(Math.floor((Date.now() - t0) / 1000)), 500);
    return () => clearInterval(id);
  }, [active]);
  return s;
}


/** Cashlight mark: a stepped balance line climbing to a lit point. */
export function LogoMark({ size = 24 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 26 26" role="img" aria-label="Cashlight" className="brand-mark">
      <defs>
        <linearGradient id="clg" x1="0" y1="1" x2="1" y2="0">
          <stop offset="0" stopColor="#86e3c2" /><stop offset="0.55" stopColor="#8cc7ff" /><stop offset="1" stopColor="#ffb48a" />
        </linearGradient>
      </defs>
      <rect x="0.5" y="0.5" width="25" height="25" rx="7" fill="var(--panel-2)" stroke="var(--border-strong)" />
      <path d="M5 18 H10 V13 H15 V8.5 H19" fill="none" stroke="url(#clg)" strokeWidth="2.3" strokeLinecap="round" strokeLinejoin="round" />
      <circle cx="20.6" cy="8.5" r="2" fill="#ffd978" />
    </svg>
  );
}


/** Day/night switch for pages outside the app shell (landing, sign in). Shares the saved choice with the shell. */
export function ThemeToggle() {
  const read = () => (document.documentElement.dataset.theme === "light" ? "light" : "dark");
  const [theme, setTheme] = useState<"light" | "dark">(read);
  const flip = () => {
    const next = theme === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = next;
    try { localStorage.setItem("cashlight.theme", next); } catch { /* ignore */ }
    setTheme(next);
  };
  return (
    <button className="theme-toggle" onClick={flip} aria-label={theme === "dark" ? "Switch to light mode" : "Switch to dark mode"} title={theme === "dark" ? "Light mode" : "Dark mode"}>
      <Icon name={theme === "dark" ? "sun" : "moon"} />
    </button>
  );
}