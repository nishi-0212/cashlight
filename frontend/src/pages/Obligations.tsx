import { FormEvent, useState } from "react";
import { api, Org } from "../api";
import { Chip, Empty, Icon, Skeleton, Spinner, Toggle, useAsync, useToast, Tone } from "../components/ui";
import { addDays, dateLabel, inr } from "../format";

type Liability = { id: string; type: string; description: string; amount: number; due_date: string; deferrable: boolean };
const TONES: Record<string, Tone> = { payroll: "aqua", rent: "sky", tax: "peach", loan: "rose", other: "butter" };

export default function Obligations({ org, onOrg }: { org: Org; onOrg: (o: Org) => void }) {
  const toast = useToast();
  const libs = useAsync<Liability[]>(() => api("/liabilities"), []);
  const [cash, setCash] = useState(String(org.opening_cash || ""));
  const [buffer, setBuffer] = useState(String(org.min_cash_buffer || ""));
  const [saving, setSaving] = useState(false);

  const [type, setType] = useState("payroll");
  const [desc, setDesc] = useState("");
  const [amount, setAmount] = useState("");
  const [due, setDue] = useState(addDays(new Date().toISOString().slice(0, 10), 14));
  const [deferrable, setDeferrable] = useState(false);
  const [adding, setAdding] = useState(false);

  async function saveCash(e: FormEvent) {
    e.preventDefault();
    setSaving(true);
    try {
      onOrg(await api<Org>("/org", { method: "PATCH", body: { opening_cash: Number(cash || 0), min_cash_buffer: Number(buffer || 0) } }));
      toast("Cash settings saved", "ok");
    } catch (e: any) {
      toast(e.message, "err");
    } finally {
      setSaving(false);
    }
  }
  async function add(e: FormEvent) {
    e.preventDefault();
    setAdding(true);
    try {
      await api("/liabilities", { body: { type, description: desc, amount: Number(amount), due_date: due, deferrable } });
      setDesc(""); setAmount("");
      libs.reload();
      toast("Obligation added", "ok");
    } catch (e: any) {
      toast(e.message, "err");
    } finally {
      setAdding(false);
    }
  }
  async function remove(id: string) {
    try {
      await api(`/liabilities/${id}`, { method: "DELETE" });
      libs.reload();
    } catch (e: any) {
      toast(e.message, "err");
    }
  }

  const total = (libs.data || []).reduce((s, l) => s + l.amount, 0);

  return (
    <>
      <div>
        <h1 className="page-title">Cash & obligations</h1>
        <p className="page-sub">What you have today and what has to go out. The forecast reads these directly.</p>
      </div>

      <div className="grid2" style={{ alignItems: "start" }}>
        <form className="card" onSubmit={saveCash}>
          <div className="card-head"><h2>Cash position</h2></div>
          <div className="card-pad stack">
            <div className="field">
              <label htmlFor="cash">Cash in bank today (₹)</label>
              <input id="cash" className="input" type="number" step="any" value={cash} onChange={(e) => setCash(e.target.value)} placeholder="250000" />
              <span className="hint">Total across the accounts you want to include.</span>
            </div>
            <div className="field">
              <label htmlFor="buf">Minimum cash buffer (₹)</label>
              <input id="buf" className="input" type="number" min="0" step="any" value={buffer} onChange={(e) => setBuffer(e.target.value)} placeholder="100000" />
              <span className="hint">A crisis is flagged when cash would fall below this. A common choice is payroll plus two weeks of fixed costs.</span>
            </div>
            <div><button className="btn primary" disabled={saving}>{saving && <Spinner />} Save</button></div>
          </div>
        </form>

        <form className="card" onSubmit={add}>
          <div className="card-head"><h2>Add an obligation</h2></div>
          <div className="card-pad stack">
            <div className="grid2" style={{ gap: 12 }}>
              <div className="field"><label htmlFor="ty">Type</label>
                <select id="ty" className="select" value={type} onChange={(e) => setType(e.target.value)}>
                  {["payroll", "rent", "tax", "loan", "other"].map((t) => <option key={t} value={t}>{t[0].toUpperCase() + t.slice(1)}</option>)}
                </select></div>
              <div className="field"><label htmlFor="am">Amount (₹)</label><input id="am" className="input" type="number" min="1" step="any" required value={amount} onChange={(e) => setAmount(e.target.value)} /></div>
              <div className="field"><label htmlFor="du">Due date</label><input id="du" className="input" type="date" required value={due} onChange={(e) => setDue(e.target.value)} /></div>
              <div className="field"><label htmlFor="de">Note</label><input id="de" className="input" value={desc} onChange={(e) => setDesc(e.target.value)} placeholder="e.g. October salaries" /></div>
            </div>
            <div className="switch"><div className="t"><b>Can be deferred</b><span className="sub">Optional spend you could delay if cash gets tight.</span></div><Toggle on={deferrable} onChange={setDeferrable} label="Can be deferred" /></div>
            <div><button className="btn primary" disabled={adding}>{adding ? <Spinner /> : <Icon name="plus" />} Add</button></div>
          </div>
        </form>
      </div>

      <div className="card">
        <div className="card-head"><h2>Upcoming obligations</h2>{libs.data?.length ? <span className="sub">{inr(total)} in total</span> : null}</div>
        {libs.loading ? <div className="card-pad stack"><Skeleton h={18} /><Skeleton h={18} /></div> : !libs.data?.length ? (
          <Empty title="Nothing scheduled">Add payroll, rent, taxes and loan payments so the forecast knows what is going out.</Empty>
        ) : (
          <table className="t">
            <thead><tr><th>Due</th><th>Type</th><th>Note</th><th className="num">Amount</th><th /></tr></thead>
            <tbody>
              {libs.data.map((l) => (
                <tr key={l.id}>
                  <td>{dateLabel(l.due_date, true)}</td>
                  <td><Chip tone={TONES[l.type] || ""}>{l.type}</Chip>{l.deferrable && <> <Chip>deferrable</Chip></>}</td>
                  <td className="sub">{l.description || "–"}</td>
                  <td className="num">{inr(l.amount)}</td>
                  <td className="num"><button className="btn sm ghost danger" aria-label="Delete" onClick={() => remove(l.id)}><Icon name="trash" size={14} /></button></td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </>
  );
}
