import { useEffect, useRef, useState } from "react";
import { api, ApiError, poll } from "../api";
import { Daily, Events, RunwayChart } from "../components/RunwayChart";
import { Chip, Empty, Icon, Seg, Skeleton, Spinner, useAsync, useElapsed, useToast } from "../components/ui";
import { dateLabel, daysUntil, inr } from "../format";
import { deleteForecastFlow, runsStore, runWhen, RunSummary, useRuns } from "../runsStore";

type Horizon = { crisis_date: string | null; crisis_day: number | null; funding_gap: number; driving_invoices: Driving[] };
type Driving = { invoice_id: string; customer_id: string; customer?: string; balance: number; expected_day: number; customer_history: boolean };
type Result = {
  as_of: string; buffer: number; opening_cash: number; confidence: "high" | "medium" | "low"; history_covered_share: number;
  scenarios: Record<"base" | "stressed" | "severe", Record<string, Horizon>>; daily: Daily; horizon: number; events?: Events;
};
type Run = { id: string; status: string; run_at?: string | null; result: (Result & { explanation?: { text: string; source: string } }) | null } | null;

const CONF_TONE = { high: "mint", medium: "butter", low: "peach" } as const;

export default function Overview({ go, org }: { go: (p: string) => void; org: { opening_cash: number; min_cash_buffer: number } }) {
  const toast = useToast();
  const latest = useAsync<Run>(() => api("/forecast/latest"), []);
  const conns = useAsync<{ invoice_count: number }>(() => api("/connections"), []);
  const { runs, selectedId } = useRuns();
  const first = useRef(true);
  const [horizon, setHorizon] = useState<30 | 60 | 90>(60);
  const [running, setRunning] = useState(false);
  const [explain, setExplain] = useState<{ text: string; source: string } | null>(null);
  const [explaining, setExplaining] = useState(false);
  const elapsed = useElapsed(running);

  useEffect(() => { runsStore.refresh(); }, []);
  // Picking a run in the sidebar (or the list below) shows that run; clearing the pick goes back to the newest.
  useEffect(() => {
    if (first.current) { first.current = false; if (!selectedId) return; }
    if (selectedId) api<NonNullable<Run>>(`/forecast/runs/${selectedId}`).then(latest.setData).catch((e) => toast(e.message, "err"));
    else latest.reload();
  }, [selectedId]);

  const run = latest.data;
  const r = run?.result && run.status === "done" ? run.result : null;
  useEffect(() => setExplain(run?.result?.explanation ?? null), [run?.id]);

  async function runForecast() {
    setRunning(true);
    try {
      const { id } = await api<{ id: string }>("/forecast/runs", { body: { horizon: 90 } });
      const done = await poll(() => api<NonNullable<Run>>(`/forecast/runs/${id}`));
      if (done.status === "failed") throw new ApiError(500, (done.result as any)?.error || "Forecast failed");
      latest.setData(done);
      runsStore.select(done.id);
      runsStore.refresh();
      toast("Forecast updated", "ok");
    } catch (e: any) {
      toast(e.message, "err");
    } finally {
      setRunning(false);
    }
  }

  async function explainIt() {
    if (!run) return;
    setExplaining(true);
    try {
      setExplain(await api(`/forecast/runs/${run.id}/explain${explain ? "?refresh=true" : ""}`, { method: "POST", body: {} }));
    } catch (e: any) {
      toast(e.message, "err");
    } finally {
      setExplaining(false);
    }
  }

  function viewRun(id: string) {
    runsStore.select(id);
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  const deleteRun = (id: string) => { deleteForecastFlow(id, toast); };

  async function draftReminder(inv: Driving) {
    try {
      await api("/actions/draft", { body: { kind: "collection_reminder", invoice_id: inv.invoice_id, forecast_run_id: run?.id } });
      toast("Draft reminder created. Review it in Approvals.", "ok");
    } catch (e: any) {
      toast(e.message, "err");
    }
  }

  const hasData = (conns.data?.invoice_count || 0) > 0;
  const hz = String(horizon);

  return (
    <>
      <div className="row between wrap">
        <div>
          <h1 className="page-title">Cash outlook</h1>
          <p className="page-sub">When cash could run short, by how much, and which invoices it is waiting on.</p>
        </div>
        <div className="row">
          <Seg value={horizon} onChange={setHorizon} options={[{ value: 30, label: "30 days" }, { value: 60, label: "60 days" }, { value: 90, label: "90 days" }]} />
          <button className="btn primary" onClick={runForecast} disabled={running || !hasData}>
            {running ? <Spinner /> : <Icon name="refresh" />} {r ? "Re-run forecast" : "Run forecast"}
          </button>
        </div>
      </div>

      {latest.loading || conns.loading ? (
        <div className="stack">
          <div className="grid4">{[0, 1, 2, 3].map((i) => <div key={i} className="card kpi"><Skeleton h={14} w={90} /><div style={{ height: 14 }} /><Skeleton h={26} w={120} /></div>)}</div>
          <div className="card card-pad"><Skeleton h={280} /></div>
        </div>
      ) : !hasData ? (
        <GetStarted go={go} />
      ) : !r ? (
        <div className="card">
          <Empty title="Ready to forecast" action={<button className="btn primary" onClick={runForecast} disabled={running}>{running ? <Spinner /> : <Icon name="sparkle" />} Run first forecast</button>}>
            Your invoices are in. Add your payroll, rent and other obligations in Obligations first for the most accurate result.
          </Empty>
        </div>
      ) : (
        <>
          <Dashboard running={running} elapsed={elapsed} r={r} horizon={horizon} hz={hz} go={go} explain={explain} explaining={explaining} onExplain={explainIt} onDraft={draftReminder} asOfIso={r.as_of} />
          {hasData && runs.length > 0 && <RecentRuns runs={runs} currentId={run?.id} onView={viewRun} onDelete={deleteRun} />}
        </>
      )}
    </>
  );
}

function GetStarted({ go }: { go: (p: string) => void }) {
  return (
    <div className="card">
      <div className="card-head"><h2>Get started in three steps</h2><Chip tone="aqua">~3 minutes</Chip></div>
      <div className="steps">
        <div className="step"><span className="n">1</span><div style={{ flex: 1 }}><b>Bring in your invoices</b><p className="sub">Upload a CSV export, or connect Zoho Books. You can download a sample file to try it out.</p></div><button className="btn" onClick={() => go("data")}>Add data</button></div>
        <div className="step"><span className="n">2</span><div style={{ flex: 1 }}><b>Add cash and upcoming obligations</b><p className="sub">Current cash, minimum buffer, payroll, rent, taxes and loan payments.</p></div><button className="btn" onClick={() => go("obligations")}>Open</button></div>
        <div className="step"><span className="n">3</span><div style={{ flex: 1 }}><b>Run the forecast</b><p className="sub">See base, stressed and severe cases for the next 30, 60 and 90 days.</p></div></div>
      </div>
    </div>
  );
}

function Dashboard({ running, elapsed, r, horizon, hz, go, explain, explaining, onExplain, onDraft, asOfIso }: {
  running: boolean; elapsed: number; r: Result; horizon: number; hz: string; go: (p: string) => void; explain: { text: string; source: string } | null;
  explaining: boolean; onExplain: () => void; onDraft: (i: Driving) => void; asOfIso: string;
}) {
  const base = r.scenarios.base[hz], stressed = r.scenarios.stressed[hz], severe = r.scenarios.severe[hz];
  const worstGap = Math.max(base.funding_gap, stressed.funding_gap, severe.funding_gap);
  const firstCrisis = [base, stressed, severe].filter((h) => h.crisis_date).sort((a, b) => (a.crisis_day! - b.crisis_day!))[0];
  const anyCrisis = !!firstCrisis;
  const days = firstCrisis ? daysUntil(firstCrisis.crisis_date) : null;
  const driving = (stressed.driving_invoices.length ? stressed : base).driving_invoices;
  const daily: Daily = {
    base: r.daily.base.slice(0, horizon + 1), stressed: r.daily.stressed.slice(0, horizon + 1), severe: r.daily.severe.slice(0, horizon + 1),
  };

  return (
    <>
      {running && (
        <div className="working" role="status">
          <Spinner /> Recalculating from your latest invoices and obligations… <span className="sub">{elapsed}s</span>
        </div>
      )}
      <section className={`verdict ${anyCrisis ? "warn" : "ok"} ${running ? "dim" : ""}`}>
        <div className="verdict-text">
          {anyCrisis ? (
            <>
              <h2>Cash dips below your {inr(r.buffer, { short: true })} minimum {days !== null && days >= 0 ? (days === 0 ? "today" : `in ${days} day${days === 1 ? "" : "s"}`) : "soon"}, on {dateLabel(firstCrisis!.crisis_date)}.</h2>
              <p>The largest shortfall in the next {horizon} days is {inr(worstGap)}{base.crisis_date ? "" : ", and only if customers pay later than usual"}.</p>
            </>
          ) : (
            <>
              <h2>You stay above {inr(r.buffer, { short: true })} for the next {horizon} days.</h2>
              <p>This holds in the base, stressed and severe cases.</p>
            </>
          )}
        </div>
        {anyCrisis && worstGap > 0 && (
          <button className="btn primary" onClick={() => { try { sessionStorage.setItem("cashlight.gap", String(Math.ceil(worstGap))); } catch { /* ignore */ } go("financing"); }}>
            <Icon name="financing" /> See bridge options
          </button>
        )}
      </section>

      <dl className={`facts ${running ? "dim" : ""}`}>
        <div><dt>Cash today</dt><dd>{inr(r.opening_cash)}</dd></div>
        <div><dt>Base case</dt><dd className={base.crisis_date ? "bad" : "good"}>{base.crisis_date ? `Short on ${dateLabel(base.crisis_date)}` : "No shortfall"}</dd></div>
        <div><dt>Stressed case</dt><dd className={stressed.crisis_date ? "bad" : "good"}>{stressed.crisis_date ? `Short on ${dateLabel(stressed.crisis_date)}` : "No shortfall"}</dd></div>
        <div><dt>Severe case</dt><dd className={severe.crisis_date ? "bad" : "good"}>{severe.crisis_date ? `Short on ${dateLabel(severe.crisis_date)}` : "No shortfall"}</dd></div>
        <div><dt>Confidence</dt><dd><Chip tone={CONF_TONE[r.confidence]}>{r.confidence}</Chip> <span className="sub">{Math.round(r.history_covered_share * 100)}% of receivables have history</span></dd></div>
      </dl>

      <div className={`card ${running ? "dim" : ""}`}>
        <div className="card-head">
          <h2>Projected cash balance</h2>
          <span className="sub">Use the strip at the bottom to jump around</span>
        </div>
        <RunwayChart daily={daily} asOf={asOfIso} buffer={r.buffer} horizon={horizon} events={r.events}
          crisisDay={{ base: base.crisis_day, stressed: stressed.crisis_day, severe: severe.crisis_day }} />
      </div>

      <div className="grid2" style={{ alignItems: "start" }}>
        <div className="card">
          <div className="card-head"><h2>Waiting on these invoices</h2><span className="sub">stressed case</span></div>
          {driving.length === 0 ? (
            <Empty title="Nothing to chase">No shortfall, so no invoices are holding things up.</Empty>
          ) : (
            <table className="t">
              <tbody>
                {driving.slice(0, 6).map((d) => (
                  <tr key={d.invoice_id}>
                    <td>
                      <div style={{ fontWeight: 500 }}>{d.customer || "Customer"}</div>
                      <div className="sub">expected in {d.expected_day} days{!d.customer_history && " · little history"}</div>
                    </td>
                    <td className="num" style={{ fontWeight: 500 }}>{inr(d.balance)}</td>
                    <td className="num"><button className="btn sm ghost" onClick={() => onDraft(d)} title="Draft a payment reminder"><Icon name="mail" size={14} /> Remind</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
        <div className="card">
          <div className="card-head"><h2>In plain words</h2><button className="btn sm" onClick={onExplain} disabled={explaining}>{explaining ? <Spinner /> : <Icon name="sparkle" size={14} />} {explain ? "Write again" : "Explain"}</button></div>
          <div className="card-pad">
            {explain ? (
              <div className="stack" style={{ gap: 8 }}>
                {explain.text.split(/\n{2,}/).map((para, i) => <p key={i} style={{ lineHeight: 1.65 }}>{para}</p>)}
                <span className="hint">{explain.source === "llm" ? "Written by the assistant from the forecast numbers only. Customer names were masked before leaving your server." : "Generated from the forecast numbers."}</span>
              </div>
            ) : (
              <p className="sub">Get a short, plain-language summary of this forecast. All the numbers come from the forecast engine, never from the language model.</p>
            )}
          </div>
        </div>
      </div>
    </>
  );
}


function RecentRuns({ runs, currentId, onView, onDelete }: { runs: RunSummary[]; currentId?: string; onView: (id: string) => void; onDelete: (id: string) => void }) {
  return (
    <div className="card">
      <div className="card-head"><h2>Recent forecasts</h2><span className="sub">Saved automatically. Open one to see exactly what it showed.</span></div>
      <div>
        {runs.map((r) => {
          const cases = r.cases ? (["base", "stressed", "severe"] as const).map((k) => ({ k, ...r.cases![k] })) : [];
          const worst = cases.filter((c) => c.crisis_date).sort((a, b) => b.funding_gap - a.funding_gap)[0];
          const first = cases.filter((c) => c.crisis_date).sort((a, b) => (a.crisis_date! < b.crisis_date! ? -1 : 1))[0];
          return (
            <div className="run-row" key={r.id}>
              <div className="grow">
                <b>{runWhen(r.run_at)}</b>
                <span className="sub"> · {r.horizon}-day outlook{r.confidence ? ` · ${r.confidence} confidence` : ""}</span>
              </div>
              {r.status === "done" && (worst
                ? <Chip tone="peach">{first && first.k !== "base" ? `${first.k[0].toUpperCase()}${first.k.slice(1)} case` : "Short"} on {dateLabel(first!.crisis_date)} · up to {inr(worst.funding_gap, { short: true })}</Chip>
                : <Chip tone="mint">No shortfall</Chip>)}
              {r.status === "failed" && <Chip tone="rose" >Failed</Chip>}
              {r.status === "pending" && <Chip>Running</Chip>}
              {r.id === currentId
                ? <span className="chip">Showing</span>
                : r.status === "done" ? <button className="btn sm" onClick={() => onView(r.id)}>Open</button> : <span style={{ width: 54 }} />}
              <button className="btn ghost sm" onClick={() => onDelete(r.id)} aria-label="Delete this forecast" title="Delete">Delete</button>
            </div>
          );
        })}
      </div>
    </div>
  );
}