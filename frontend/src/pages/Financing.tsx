import { FormEvent, ReactNode, useEffect, useRef, useState } from "react";
import { api, ApiError, poll } from "../api";
import { Chip, Empty, Icon, Spinner, Toggle, useElapsed, useToast, Tone } from "../components/ui";
import { inr } from "../format";
import { useRuns } from "../runsStore";

type Ranked = {
  name: string; type: string; website: string | null; linkedin_url?: string | null; score: number;
  components: Record<string, number>; needs_check: string[]; rationale: string[];
};
type Step = { name: string; state: "cached" | "checking" | "verified" | "unverified" | "skipped" | "failed" | "timeout"; note: string };
type Rejected = { name: string; type: string; reasons: string[] };
type Discovery = {
  id: string; status: string; requirement?: { amount_needed: number; needed_within_days: number; is_msme: boolean; vc_backed: boolean; has_invoices_on_large_buyers: boolean };
  result: { message: string | null; notes: string[]; ranked: Ranked[]; rejected: Rejected[]; candidates_to_review: { name: string; website: string | null }[]; progress?: Step[]; error?: string } | null;
};
const TYPE_LABEL: Record<string, [string, Tone]> = {
  treds: ["TReDS · invoice discounting", "mint"], venture_debt: ["Venture debt", "aqua"], invoice_fintech: ["Invoice financing", "sky"], nbfc: ["NBFC", "peach"],
};
/** One plain label instead of four sub-scores. */
function matchLabel(p: Ranked): [string, Tone] {
  if (p.needs_check.length >= 3) return ["Not confirmed yet", "butter"];
  if (p.score >= 0.6) return ["Strong match", "mint"];
  if (p.score >= 0.35) return ["Possible match", "sky"];
  return ["Weak match", "peach"];
}
const CHECK_LABEL: Record<string, string> = { geography: "Countries served", "ticket size": "Minimum and maximum amount", eligibility: "Who can apply" };

function linkify(text: string): ReactNode {
  const parts = text.split(/(https?:\/\/[^\s,)]+)/g);
  return parts.map((p, i) => (/^https?:\/\//.test(p) ? <a key={i} href={p} target="_blank" rel="noreferrer noopener">{new URL(p).hostname}</a> : <span key={i}>{p}</span>));
}

export default function Financing() {
  const toast = useToast();
  let gap0 = "";
  try { gap0 = sessionStorage.getItem("cashlight.gap") || ""; } catch { /* ignore */ }
  const [amount, setAmount] = useState(gap0);
  const [within, setWithin] = useState("30");
  const [msme, setMsme] = useState(true);
  const [vc, setVc] = useState(false);
  const [large, setLarge] = useState(false);
  const [busy, setBusy] = useState(false);
  const [res, setRes] = useState<Discovery | null>(null);
  const [force, setForce] = useState(false);
  const elapsed = useElapsed(busy);
  const { runs, selectedId, loaded } = useRuns();
  // Financing results belong to the forecast that is selected in the sidebar.
  const fid = selectedId ?? runs.find((x) => x.status === "done")?.id ?? null;
  const token = useRef(0);

  useEffect(() => {
    if (!loaded) return;
    const mine = ++token.current;
    setRes(null);
    setBusy(false);
    (async () => {
      try {
        const d = await api<Partial<Discovery>>(`/discovery/latest${fid ? `?forecast_run_id=${fid}` : ""}`, { quiet: true });
        if (mine !== token.current || !d.id) return;
        const run = d as Discovery;
        const q = run.requirement;
        if (q) { setAmount(String(q.amount_needed)); setWithin(String(q.needed_within_days)); setMsme(q.is_msme); setVc(q.vc_backed); setLarge(q.has_invoices_on_large_buyers); }
        setRes(run);
        if (run.status === "pending") {
          setBusy(true);
          const done = await poll(() => api<Discovery>(`/discovery/runs/${run.id}/providers`, { quiet: true }), 150, 900, (x) => { if (mine === token.current) setRes(x); });
          if (mine === token.current) setRes(done);
        }
      } catch { /* nothing saved yet */ } finally { if (mine === token.current) setBusy(false); }
    })();
  }, [fid, loaded]);

  async function find(e: FormEvent) {
    e.preventDefault();
    const mine = ++token.current;
    setBusy(true);
    setRes(null);
    try {
      const { id } = await api<{ id: string }>("/discovery/runs", {
        body: { amount_needed: Number(amount), needed_within_days: Number(within || 30), is_msme: msme, vc_backed: vc, has_invoices_on_large_buyers: large, force, forecast_run_id: fid },
      });
      const done = await poll(() => api<Discovery>(`/discovery/runs/${id}/providers`, { quiet: true }), 150, 900, (d) => { if (mine === token.current) setRes(d); });
      if (done.status === "failed") throw new ApiError(500, done.result?.error || "Discovery failed");
      setRes(done);
    } catch (e: any) {
      toast(e.message, "err");
    } finally {
      setBusy(false);
    }
  }

  async function draftEnquiry(p: Ranked) {
    try {
      await api("/actions/draft", { body: { kind: "financing_enquiry", provider_name: p.name, amount_needed: Number(amount), forecast_run_id: fid } });
      toast(`Draft enquiry to ${p.name} created. Review it in Approvals.`, "ok");
    } catch (e: any) {
      toast(e.message, "err");
    }
  }

  const r = res?.result;

  return (
    <>
      <div>
        <h1 className="page-title">Bridge financing</h1>
        <p className="page-sub">Options matched to the business, with the source behind every claim. Nothing is contacted without approval.</p>
      </div>

      <div className="grid2" style={{ alignItems: "start" }}>
        <form className="card" onSubmit={find}>
          <div className="card-head"><h2>Financing needed</h2></div>
          <div className="card-pad stack">
            <div className="grid2" style={{ gap: 12 }}>
              <div className="field"><label htmlFor="a">Amount needed (₹)</label><input id="a" className="input" type="number" min="1" step="any" required value={amount} onChange={(e) => setAmount(e.target.value)} placeholder="500000" />
                <span className="hint">{amount ? inr(Number(amount)) : "Prefilled from the forecast gap"}</span></div>
              <div className="field"><label htmlFor="w">Needed within (days)</label><input id="w" className="input" type="number" min="1" value={within} onChange={(e) => setWithin(e.target.value)} /></div>
            </div>
            <div>
              <div className="switch"><div className="t"><b>Registered as an MSME</b><span className="sub">Required for TReDS platforms.</span></div><Toggle on={msme} onChange={setMsme} label="MSME" /></div>
              <div className="switch"><div className="t"><b>Venture-capital backed</b><span className="sub">Venture debt is usually limited to VC-backed startups.</span></div><Toggle on={vc} onChange={setVc} label="VC backed" /></div>
              <div className="switch"><div className="t"><b>Customers include large corporates, PSUs or government bodies</b><span className="sub">TReDS platforms lend against the buyer's credit, so they apply only when some invoices are raised on such buyers. Leave off if unsure.</span></div><Toggle on={large} onChange={setLarge} label="Large buyers" /></div>
            </div>
            <div className="switch"><div className="t"><b>Re-read provider websites</b><span className="sub">Off by default: sources checked in the last 30 days are reused, which is much faster.</span></div><Toggle on={force} onChange={setForce} label="Re-read" /></div>
            <div><button className="btn primary" disabled={busy || !amount}>{busy ? <Spinner /> : <Icon name="financing" />} {busy ? "Searching…" : "Find options"}</button></div>
          </div>
        </form>
        <CostTools />
      </div>

      {r && (
        <>
          {busy && <ProgressCard steps={r.progress || []} elapsed={elapsed} />}
          {!large && !busy && r.rejected.some((p) => p.reasons.some((x) => x.includes("TReDS") && x.includes("none identified"))) && (
            <div className="callout info"><Icon name="sparkle" /><span>TReDS platforms are left out because no large corporate, PSU or government customers were selected. If any invoices are on such buyers, turn that option on and search again. TReDS is often the cheapest option for MSMEs.</span></div>
          )}
          {r.notes.map((n, i) => <div key={i} className="callout info"><Icon name="sparkle" /><span>{n}</span></div>)}
          <div className="card">
            <div className="card-head"><h2>Matches</h2><span className="sub">{busy ? "Preliminary · updates as sources are read" : `${r.ranked.length} of ${r.ranked.length + r.rejected.length} providers fit`}</span></div>
            {r.ranked.length === 0 ? (
              <Empty title="No suitable provider found">{r.message || "None of the providers in the registry fit this requirement. The reasons are listed below."}</Empty>
            ) : r.ranked.map((p, idx) => (
              <div className="provider" key={p.name} style={{ animationDelay: `${idx * 40}ms` }}>
                <div className="row between wrap">
                  <div className="row" style={{ gap: 10 }}>
                    <b style={{ fontSize: 14, fontWeight: 550 }}>{p.name}</b>
                    <Chip tone={(TYPE_LABEL[p.type] || ["", ""])[1] as Tone}>{(TYPE_LABEL[p.type] || [p.type])[0]}</Chip>
                  </div>
                  <div className="row">
                    {p.website && <a className="btn sm ghost" href={p.website} target="_blank" rel="noreferrer noopener"><Icon name="external" size={14} /> Website</a>}
                    {p.linkedin_url && <a className="btn sm ghost" href={p.linkedin_url} target="_blank" rel="noreferrer noopener"><Icon name="link" size={14} /> LinkedIn</a>}
                    <button className="btn sm" onClick={() => draftEnquiry(p)}><Icon name="mail" size={14} /> Draft enquiry</button>
                  </div>
                </div>
                {(() => { const [lab, tone] = matchLabel(p); return <div className="row" style={{ gap: 8 }}><Chip tone={tone}>{lab}</Chip></div>; })()}
                {p.rationale.filter((l) => !l.startsWith("Not yet verified")).length > 0 && (
                  <div className="rationale"><div className="hint">Confirmed on the provider's site</div>{p.rationale.filter((l) => !l.startsWith("Not yet verified")).map((l, i) => <div key={i}>{linkify(l)}</div>)}</div>
                )}
                {p.needs_check.length > 0 && (
                  <div className="rationale"><div className="hint">Still to confirm with the provider</div><div>{p.needs_check.map((c) => CHECK_LABEL[c] || c).join(", ")}</div></div>
                )}
              </div>
            ))}
          </div>

          {r.rejected.length > 0 && (
            <details className="card">
              <summary className="card-head" style={{ cursor: "pointer", listStyle: "none" }}><h2>Not a fit ({r.rejected.length})</h2><span className="sub">Reason for each</span></summary>
              <table className="t"><tbody>
                {r.rejected.map((p) => (
                  <tr key={p.name}><td style={{ width: "30%" }}><b style={{ fontWeight: 500 }}>{p.name}</b></td><td className="sub">{p.reasons.join(" ")}</td></tr>
                ))}
              </tbody></table>
            </details>
          )}

          {r.candidates_to_review.length > 0 && (
            <div className="card">
              <div className="card-head"><h2>New candidates from search</h2><span className="sub">Not ranked until reviewed</span></div>
              <table className="t"><tbody>{r.candidates_to_review.slice(0, 10).map((c) => <tr key={c.name}><td>{c.name}</td><td className="sub">{c.website}</td></tr>)}</tbody></table>
            </div>
          )}
          <p className="hint">Ranking is for information only. Cashlight is not a lender or a loan marketplace, and listed terms must be confirmed with each provider.</p>
        </>
      )}
    </>
  );
}

const STATE_LABEL: Record<Step["state"], string> = {
  cached: "Up to date", checking: "Reading site", verified: "Confirmed", unverified: "Nothing confirmed", skipped: "Skipped", failed: "Failed", timeout: "Too slow",
};
const STATE_TONE: Record<Step["state"], Tone> = { cached: "sky", checking: "aqua", verified: "mint", unverified: "butter", skipped: "", failed: "rose", timeout: "peach" };

function ProgressCard({ steps, elapsed }: { steps: Step[]; elapsed: number }) {
  const total = steps.length || 1;
  const done = steps.filter((x) => x.state !== "checking").length;
  const pct = steps.length ? Math.round((done / total) * 100) : 4;
  return (
    <div className="card progress-card" role="status" aria-live="polite">
      <div className="card-head">
        <h2><Spinner /> Checking provider sources</h2>
        <span className="sub">{steps.length ? `${done} of ${total} ready` : "Starting"} · {elapsed}s</span>
      </div>
      <div className="meter"><i style={{ width: `${pct}%` }} /></div>
      <ul className="checklist">
        {steps.map((x) => (
          <li key={x.name} className={x.state}>
            <span className="st">{x.state === "checking" ? <Spinner /> : <Chip tone={STATE_TONE[x.state]}>{STATE_LABEL[x.state]}</Chip>}</span>
            <b>{x.name}</b><span className="sub">{x.note}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function CostTools() {
  const toast = useToast();
  const [value, setValue] = useState("1000000");
  const [rate, setRate] = useState("97");
  const [days, setDays] = useState("90");
  const [fees, setFees] = useState("0");
  const [out, setOut] = useState<{ advance: number; discount: number; cost_of_advance_pct: number; annualised_pct: number } | null>(null);

  async function calc(e: FormEvent) {
    e.preventDefault();
    try {
      setOut(await api("/costing/invoice-discounting", { body: { invoice_value: Number(value), advance_rate: Number(rate) / 100, days: Number(days), fees: Number(fees || 0) } }));
    } catch (e: any) {
      toast(e.message, "err");
    }
  }
  return (
    <form className="card" onSubmit={calc}>
      <div className="card-head"><h2>Compare costs on one basis</h2><Chip tone="sky">annualised</Chip></div>
      <div className="card-pad stack">
        <p className="sub">Annualised cost = (fees + discount) ÷ amount advanced × (365 ÷ days financed). Try an invoice-discounting offer:</p>
        <div className="grid2" style={{ gap: 12 }}>
          <div className="field"><label>Invoice value (₹)</label><input className="input" type="number" min="1" value={value} onChange={(e) => setValue(e.target.value)} /></div>
          <div className="field"><label>Advance (% of value)</label><input className="input" type="number" min="1" max="100" step="any" value={rate} onChange={(e) => setRate(e.target.value)} /></div>
          <div className="field"><label>Days financed</label><input className="input" type="number" min="1" value={days} onChange={(e) => setDays(e.target.value)} /></div>
          <div className="field"><label>Extra fees (₹)</label><input className="input" type="number" min="0" value={fees} onChange={(e) => setFees(e.target.value)} /></div>
        </div>
        <div className="row"><button className="btn">Calculate</button>
          {out && <div className="row" style={{ gap: 18, marginLeft: 8 }}>
            <div><div className="hint">Amount received</div><b>{inr(out.advance)}</b></div>
            <div><div className="hint">Cost of advance</div><b>{out.cost_of_advance_pct}%</b></div>
            <div><div className="hint">Annualised</div><b style={{ color: "var(--aqua)" }}>{out.annualised_pct}%</b></div>
          </div>}</div>
      </div>
    </form>
  );
}