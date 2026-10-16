import { useEffect, useRef, useState } from "react";

type Tone = "sky" | "peach" | "mint" | "butter" | "rose";
const STOPS: { id: string; tab: string; tone: Tone; tag: string; head: string; body: string }[] = [
  { id: "data", tab: "Data", tone: "sky", tag: "Data tab", head: "Bring in your invoices", body: "Upload a CSV from Tally, Zoho, Excel or your billing tool, or connect Zoho Books. Columns are matched by name and dates are read day-first. Rows it cannot read are listed with their line number, never guessed." },
  { id: "obl", tab: "Obligations", tone: "peach", tag: "Obligations tab", head: "Tell it what goes out", body: "Current cash, the minimum you never want to go below, and upcoming payroll, rent, GST and EMIs. Mark what can wait. The forecast subtracts each one on its date." },
  { id: "ov", tab: "Overview", tone: "mint", tag: "Overview tab", head: "See the first short day", body: "Each open invoice lands on the day that customer usually pays. You get three versions of the next 90 days, the first day cash falls short, and one button to look for bridge financing with the gap already filled in." },
  { id: "fin", tab: "Financing", tone: "butter", tag: "Financing tab", head: "Compare ways to cover it", body: "Providers are filtered by your eligibility, then ranked. Every fact links to the page it came from. If nothing fits, it says so and shows why each one was ruled out." },
  { id: "app", tab: "Approvals", tone: "rose", tag: "Approvals tab", head: "Nothing leaves without you", body: "Payment reminders and provider enquiries wait here as drafts. You read each one and approve or reject it. Every approval is logged." },
];
const DWELL = 5200;

function Mock({ id }: { id: string }) {
  const [approved, setApproved] = useState(false);
  useEffect(() => {
    setApproved(false);
    if (id !== "app") return;
    const t = setTimeout(() => setApproved(true), 2600);
    return () => clearTimeout(t);
  }, [id]);

  if (id === "data")
    return (
      <div className="tm-card">
        {[["Northwind Retail", "INV-024", "26 Oct", "₹3,40,000"], ["Sunrise Logistics", "INV-023", "28 Oct", "₹5,20,000"], ["Orbit Software", "INV-021", "3 Nov", "₹4,10,000"], ["Kaveri Textiles", "INV-022", "10 Nov", "₹2,75,000"]].map((r, i) => (
          <div className="tm-row in" style={{ animationDelay: `${0.15 + i * 0.28}s` }} key={r[1]}><span className="grow">{r[0]}<em>{r[1]}</em></span><span className="muted">due {r[2]}</span><b>{r[3]}</b></div>
        ))}
        <div className="tm-foot in" style={{ animationDelay: "1.4s" }}><span className="chip mint">24 invoices read</span><span className="chip butter">1 skipped: line 9</span></div>
      </div>
    );
  if (id === "obl")
    return (
      <div className="tm-card">
        {[["Cash in bank today", "₹7,20,000", "sky"], ["Minimum to keep", "₹3,00,000", "rose"], ["Payroll · 25 Oct", "₹3,80,000", "peach"], ["GST · 6 Nov", "₹1,42,000", "peach"]].map((r, i) => (
          <div className="tm-row in" style={{ animationDelay: `${0.15 + i * 0.28}s` }} key={r[0]}><span className={`tm-dot ${r[2]}`} /><span className="grow">{r[0]}</span><b>{r[1]}</b></div>
        ))}
      </div>
    );
  if (id === "ov")
    return (
      <div className="tm-card pad">
        <div className="tm-verdict in"><span className="tm-pulse" />Severe case dips ₹2.4 L below your minimum on 1 Nov</div>
        <svg viewBox="0 0 520 150" width="100%" role="img" aria-label="Example forecast with three scenarios">
          <rect x="0" y="96" width="520" height="54" fill="var(--rose)" opacity=".09" />
          <line x1="0" x2="520" y1="96" y2="96" stroke="var(--rose)" strokeDasharray="4 4" opacity=".7" />
          <path className="tm-draw" pathLength={1} d="M0 40 C40 40 40 62 70 62 L150 62 C175 62 175 30 200 30 L330 30 C350 30 350 16 380 16 L520 16" fill="none" stroke="var(--sc-base)" strokeWidth="3" strokeLinecap="round" />
          <path className="tm-draw d2" pathLength={1} d="M0 40 C40 40 40 74 70 74 L150 74 C175 74 175 106 200 106 L330 106 C350 106 350 60 380 60 L520 60" fill="none" stroke="var(--sc-severe)" strokeWidth="3" strokeLinecap="round" strokeDasharray="0.1 7" />
          <circle cx="200" cy="106" r="5" fill="var(--sc-severe)" className="tm-late" />
        </svg>
      </div>
    );
  if (id === "fin")
    return (
      <div className="tm-card pad">
        {[["Example provider A", "Invoice discounting", 86], ["Example provider B", "TReDS", 81], ["Example provider C", "NBFC", 74]].map((r, i) => (
          <div className="tm-prov in" style={{ animationDelay: `${0.15 + i * 0.3}s` }} key={r[0] as string}>
            <span className="grow"><b>{r[0]}</b><em>{r[1]}</em></span>
            <span className="tm-bar"><i style={{ ["--w" as any]: `${r[2]}%`, animationDelay: `${0.4 + i * 0.3}s` }} /></span>
            <b className="num">{r[2]}</b>
          </div>
        ))}
        <div className="tm-note in" style={{ animationDelay: "1.3s" }}>Settlement time not found for one provider. Please verify.</div>
      </div>
    );
  return (
    <div className="tm-card pad">
      <div className="muted">Draft to Sunrise Logistics</div>
      <b className="tm-subj">Payment reminder: invoice 023</b>
      <p className="muted">Hello, a friendly reminder that ₹5,20,000 is due on 28 Oct. Please let us know if anything is holding it up.</p>
      <div className="row" style={{ marginTop: 6 }}>
        <span className={`tm-btn ${approved ? "ok" : ""}`}>{approved ? "Approved and sent" : "Approve and send"}</span>
        <span className="tm-btn ghost">Reject</span>
      </div>
    </div>
  );
}

export function Tour() {
  const [cur, setCur] = useState(0);
  const [paused, setPaused] = useState(false);
  const [tick, setTick] = useState(0);
  const reduced = useRef(typeof matchMedia !== "undefined" && matchMedia("(prefers-reduced-motion: reduce)").matches);
  useEffect(() => {
    if (paused || reduced.current) return;
    const t = setTimeout(() => setCur((c) => (c + 1) % STOPS.length), DWELL);
    return () => clearTimeout(t);
  }, [cur, paused, tick]);
  const s = STOPS[cur];
  const pick = (i: number) => { setCur(i); setTick((t) => t + 1); };
  return (
    <div className="tour" onMouseEnter={() => setPaused(true)} onMouseLeave={() => setPaused(false)} onFocus={() => setPaused(true)} onBlur={() => setPaused(false)}>
      <div className="tour-tabs" role="tablist" aria-label="Product tour">
        {STOPS.map((st, i) => (
          <button key={st.id} role="tab" aria-selected={i === cur} className={`tour-tab ${i === cur ? "on" : ""}`} style={{ ["--c" as any]: `var(--${st.tone})` }} onClick={() => pick(i)}>
            <span className="d" />{st.tab}
            <i className={i < cur ? "full" : i === cur && !paused && !reduced.current ? "run" : i === cur ? "hold" : ""} style={i === cur ? { animationDuration: `${DWELL}ms` } : undefined} key={`${i}-${cur}-${tick}`} />
          </button>
        ))}
      </div>
      <div className="tour-body" key={s.id}>
        <div className="tour-copy">
          <span className="chip" style={{ background: `var(--${s.tone}-bg)`, color: `var(--${s.tone})` }}>{s.tag}</span>
          <h3>{s.head}</h3>
          <p>{s.body}</p>
          {cur < STOPS.length - 1 && <button className="tour-next" onClick={() => pick(cur + 1)}>Next: {STOPS[cur + 1].tab} →</button>}
        </div>
        <div className="tour-stage"><Mock id={s.id} /></div>
      </div>
    </div>
  );
}
