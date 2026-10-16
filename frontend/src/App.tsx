import { useCallback, useEffect, useState } from "react";
import { api, loadSession, Org, saveSession, Session, setUnauthorizedHandler } from "./api";
import { ActivityBar, Icon, LogoMark, ToastProvider, useToast } from "./components/ui";
import { deleteForecastFlow, runsStore, runWhen, useRuns } from "./runsStore";
import Approvals from "./pages/Approvals";
import Auth from "./pages/Auth";
import Landing from "./pages/Landing";
import Data from "./pages/Data";
import Financing from "./pages/Financing";
import Obligations from "./pages/Obligations";
import Overview from "./pages/Overview";

// The order is the order of work: bring data in, add what goes out, read the forecast, then act on it.
const NAV = [
  { id: "data", label: "Data", step: 1, group: "Set up", dot: "var(--sky)", icon: "data", hint: "Invoices in" },
  { id: "obligations", label: "Obligations", step: 2, group: "Set up", dot: "var(--peach)", icon: "obligations", hint: "Cash and bills" },
  { id: "overview", label: "Overview", step: 3, group: "Forecast", dot: "var(--mint)", icon: "overview", hint: "Your 90 days" },
  { id: "financing", label: "Financing", step: 4, group: "Act", dot: "var(--aqua)", icon: "financing", hint: "Bridge options" },
  { id: "approvals", label: "Approvals", step: 5, group: "Act", dot: "var(--rose)", icon: "approvals", hint: "You decide" },
] as const;
type PageId = (typeof NAV)[number]["id"];

function currentPage(): PageId | null {
  const h = window.location.hash.replace(/^#\/?/, "").split("?")[0];
  return (NAV.find((n) => n.id === h)?.id as PageId) ?? null;
}

function Shell({ session, onSignOut }: { session: Session; onSignOut: () => void }) {
  const [page, setPage] = useState<PageId | null>(currentPage());
  const [dataTick, setDataTick] = useState(0);
  useEffect(() => { const f = () => setDataTick((n) => n + 1); window.addEventListener("cashlight:data", f); return () => window.removeEventListener("cashlight:data", f); }, []);
  const [done, setDone] = useState<Record<string, boolean>>({});
  const toast = useToast();
  const { runs, selectedId } = useRuns();
  const [org, setOrg] = useState<Org>(session.org);
  const [pending, setPending] = useState(0);
  const [theme, setTheme] = useState<"dark" | "light">(() => {
    try { return (localStorage.getItem("cashlight.theme") as "dark" | "light") || "dark"; } catch { return "dark"; }
  });

  useEffect(() => {
    const on = () => {
      const p = currentPage();
      setPage(p);
      if (!p && !window.location.hash.startsWith("#/home")) window.location.hash = "#/overview";
    };
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    try { localStorage.setItem("cashlight.theme", theme); } catch { /* ignore */ }
  }, [theme]);
  useEffect(() => {
    api<any[]>("/actions").then((d) => setPending(d.filter((x) => x.status === "pending").length)).catch(() => {});
  }, [page]);
  // Which steps are finished, so the sidebar can show progress through the flow.
  useEffect(() => {
    Promise.all([api<{ invoice_count: number }>("/connections", { quiet: true }), api<any[]>("/liabilities", { quiet: true })])
      .then(([c, l]) => {
        setDone((d) => ({ ...d, data: c.invoice_count > 0, obligations: l.length > 0 }));
        if (!currentPage() && !window.location.hash.startsWith("#/home")) window.location.hash = c.invoice_count > 0 ? "#/overview" : "#/data"; // first visit: start where the work starts
      }).catch(() => { if (!currentPage() && !window.location.hash.startsWith("#/home")) window.location.hash = "#/overview"; });
  }, [page, dataTick]);
  useEffect(() => { runsStore.refresh(); }, []);
  useEffect(() => () => runsStore.reset(), []);

  const go = useCallback((p: string) => { window.location.hash = `#/${p}`; }, []);
  const title = NAV.find((n) => n.id === page)?.label || "";
  const idx = NAV.findIndex((n) => n.id === page);
  const prev = idx > 0 ? NAV[idx - 1] : null, next = idx >= 0 && idx < NAV.length - 1 ? NAV[idx + 1] : null;
  const isDone = (id: string) => (id === "overview" ? runs.some((r) => r.status === "done") : !!done[id]);
  const openRun = (id: string) => { runsStore.select(id); go("overview"); };
  const deleteRun = (id: string) => { deleteForecastFlow(id, toast); };
  const recent = runs.filter((r) => r.status === "done").slice(0, 6);

  return (
    <div className="shell">
      <aside className="sidebar">
        <a className="brand" href="#/home" title="Back to the home page"><LogoMark size={24} />Cashlight</a>
        <div className="org-pill"><span>Workspace</span><b>{org.name}</b></div>
        <nav className="nav" aria-label="Main">
          {NAV.map((n, i) => (
            <div key={n.id}>
              {(i === 0 || NAV[i - 1].group !== n.group) && <div className="nav-group">{n.group}</div>}
              <a className={page === n.id ? "active" : ""} style={{ ["--dot" as any]: n.dot }} href={`#/${n.id}`} aria-current={page === n.id ? "page" : undefined}>
                <span className={`step-n ${isDone(n.id) ? "ok" : ""}`}>{isDone(n.id) ? <Icon name="check" size={11} /> : n.step}</span>{n.label}
                {n.id === "approvals" && pending > 0 && <span className="badge">{pending}</span>}
              </a>
            </div>
          ))}
        </nav>
        {recent.length > 0 && (
          <div className="recents" aria-label="Recent forecasts">
            <div className="nav-group">Recent forecasts</div>
            {recent.map((r) => {
              const short = r.cases && (["base", "stressed", "severe"] as const).some((k) => r.cases![k].crisis_date);
              const on = page === "overview" && (selectedId ? selectedId === r.id : r.id === recent[0].id);
              return (
                <div key={r.id} className={`recent ${on ? "on" : ""}`}>
                  <button className="recent-open" onClick={() => openRun(r.id)} title={short ? "Cash dips below your minimum in at least one case" : "No shortfall"}>
                    <i style={{ background: short ? "var(--peach)" : "var(--mint)" }} />{runWhen(r.run_at)}
                  </button>
                  <button className="recent-del" onClick={() => deleteRun(r.id)} aria-label={`Delete forecast from ${runWhen(r.run_at)}`} title="Delete">×</button>
                </div>
              );
            })}
          </div>
        )}
        <div className="sidebar-foot">
          <a className="foot-link" href="#/home"><Icon name="overview" /> Home page</a>
          <button onClick={() => setTheme(theme === "dark" ? "light" : "dark")}><Icon name={theme === "dark" ? "sun" : "moon"} /> {theme === "dark" ? "Light mode" : "Dark mode"}</button>
          <button onClick={onSignOut}><Icon name="logout" /> Sign out</button>
          <div className="sub" style={{ padding: "6px 10px", overflow: "hidden", textOverflow: "ellipsis" }}>{session.email}</div>
        </div>
      </aside>
      <main className="main">
        <div className="topbar"><h1>{title}</h1><span className="sub">{org.currency} · {org.country}</span></div>
        <div className="content" key={`${page}-${dataTick}`}>
          {page === null && <div className="sub">Loading…</div>}
          {page === "overview" && <Overview go={go} org={org} />}
          {page === "data" && <Data onOrg={setOrg} go={go} />}
          {page === "obligations" && <Obligations org={org} onOrg={setOrg} />}
          {page === "financing" && <Financing />}
          {page === "approvals" && <Approvals onCount={setPending} />}
          {page && (prev || next) && (
            <div className="stepfoot">
              {prev ? <a className="btn ghost" href={`#/${prev.id}`}>← {prev.label}</a> : <span />}
              {next && <a className="btn" href={`#/${next.id}`}>Next: {next.label} <span className="sub">{next.hint}</span> →</a>}
            </div>
          )}
        </div>
      </main>
      <nav className="mobile-nav" aria-label="Main (mobile)">
        {NAV.map((n) => (
          <a key={n.id} className={page === n.id ? "active" : ""} style={{ ["--dot" as any]: n.dot }} href={`#/${n.id}`}>
            <Icon name={n.icon} size={18} />{n.label}
            {n.id === "approvals" && pending > 0 && <span className="badge">{pending}</span>}
          </a>
        ))}
      </nav>
    </div>
  );
}

export default function App() {
  const [session, setSession] = useState<Session | null>(() => loadSession());
  const signOut = useCallback(() => { saveSession(null); setSession(null); }, []);
  useEffect(() => setUnauthorizedHandler(signOut), [signOut]);
  useEffect(() => {
    const t = (() => { try { return localStorage.getItem("cashlight.theme"); } catch { return null; } })();
    document.documentElement.dataset.theme = t === "light" ? "light" : "dark";
  }, []);
  const [hash, setHash] = useState(window.location.hash);
  useEffect(() => {
    const on = () => { setHash(window.location.hash); if (window.location.hash.startsWith("#/")) window.scrollTo(0, 0); };
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  // Anchors such as #how scroll inside the landing page; only #/login and #/signup are routes.
  const authMode = hash.startsWith("#/signup") ? "signup" : hash.startsWith("#/login") ? "login" : null;
  return (
    <ToastProvider>
      <ActivityBar />
      {session ? (hash.startsWith("#/home") ? <Landing signedIn /> : <Shell session={session} onSignOut={signOut} />) : authMode ? <Auth onAuthed={(s) => { setSession(s); window.location.hash = "#/overview"; }} initial={authMode} /> : <Landing />}
    </ToastProvider>
  );
}