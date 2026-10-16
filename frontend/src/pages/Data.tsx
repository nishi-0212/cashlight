import { DragEvent, useRef, useState } from "react";
import { api, API_BASE, Org } from "../api";
import { runsStore } from "../runsStore";
import { addDays } from "../format";
import { Chip, Empty, Icon, Seg, Skeleton, Spinner, useAsync, useToast } from "../components/ui";
import { dateLabel, inr } from "../format";

type Conns = {
  connections: { id: string; source: string; last_sync_at: string | null; external_org_id: string | null }[];
  invoice_count: number;
  zoho_configured: boolean;
};
type Invoice = { id: string; number: string; customer: string; due_date: string; amount: number; balance: number; status: string; days_overdue: number };
type ImportResult = { imported: number; created: number; updated?: number; skipped?: number; errors: { row: number | null; error: string; level?: string }[]; error_count: number };

export default function Data({ onOrg, go }: { onOrg: (o: Org) => void; go: (p: string) => void }) {
  const toast = useToast();
  const conns = useAsync<Conns>(() => api("/connections"), []);
  const [filter, setFilter] = useState<"open" | "paid" | "all">("open");
  const invoices = useAsync<Invoice[]>(() => api(`/invoices${filter === "all" ? "" : `?status=${filter}`}`), [filter, conns.data?.invoice_count]);
  const [kind, setKind] = useState<"invoices" | "bank">("invoices");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<ImportResult | null>(null);
  const [over, setOver] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);

  async function upload(file: File) {
    setBusy(true);
    setResult(null);
    try {
      const form = new FormData();
      form.append("kind", kind);
      form.append("file", file);
      const r = await api<ImportResult>("/connections/csv", { form });
      setResult(r);
      toast(`Imported ${r.imported} ${kind === "invoices" ? "invoices" : "transactions"}`, "ok");
      conns.reload();
    } catch (e: any) {
      toast(e.message, "err");
    } finally {
      setBusy(false);
    }
  }
  function onDrop(e: DragEvent) {
    e.preventDefault();
    setOver(false);
    const f = e.dataTransfer.files?.[0];
    if (f) upload(f);
  }

  async function loadSample() {
    setBusy(true);
    try {
      const csv = await (await fetch(`${API_BASE}/api/sample/invoices.csv`)).text();
      const form = new FormData();
      form.append("kind", "invoices");
      form.append("file", new File([csv], "sample-invoices.csv", { type: "text/csv" }));
      await api("/connections/csv", { form });
      const today = new Date().toISOString().slice(0, 10);
      const org = await api<Org>("/org", { method: "PATCH", body: { opening_cash: 250000, min_cash_buffer: 100000 } });
      onOrg(org);
      await api("/liabilities", { body: { type: "rent", description: "Office rent (sample)", amount: 90000, due_date: addDays(today, 5), deferrable: false } });
      await api("/liabilities", { body: { type: "payroll", description: "Payroll (sample)", amount: 550000, due_date: addDays(today, 20), deferrable: false } });
      toast("Sample data loaded. Head to Overview to run the forecast.", "ok");
      conns.reload();
    } catch (e: any) {
      toast(e.message, "err");
    } finally {
      setBusy(false);
    }
  }

  async function connectZoho() {
    try {
      const { url } = await api<{ url: string }>("/connections/zoho/oauth/start", { body: {} });
      window.location.href = url;
    } catch (e: any) {
      toast(e.message, "err");
    }
  }
  const [syncing, setSyncing] = useState(false);
  async function sync(id: string) {
    setSyncing(true);
    try {
      const r = await api<{ fetched: number }>(`/connections/${id}/sync`, { body: {} });
      toast(`Synced ${r.fetched} invoices from Zoho Books`, "ok");
      conns.reload();
    } catch (e: any) {
      toast(e.message, "err");
    } finally {
      setSyncing(false);
    }
  }

  async function clearAll() {
    if (!window.confirm("Clear all data?\n\nThis removes every invoice, bank row, obligation and saved forecast in this workspace. It cannot be undone. Your cash and minimum-buffer settings stay.")) return;
    setBusy(true);
    try {
      await api("/data", { method: "DELETE" });
      setResult(null);
      runsStore.reset();
      runsStore.refresh();
      toast("All data cleared. You can start fresh.", "ok");
      conns.reload();
      invoices.reload();
      window.dispatchEvent(new Event("cashlight:data"));
    } catch (e: any) {
      toast(e.message, "err");
    } finally {
      setBusy(false);
    }
  }

  const zoho = conns.data?.connections.find((c) => c.source === "zoho");
  const hasData = (conns.data?.invoice_count || 0) > 0;

  return (
    <>
      <div className="row between wrap">
        <div>
          <h1 className="page-title">Data</h1>
          <p className="page-sub">Where your receivables and payment history come from. Everything stays in your workspace.</p>
        </div>
        <div className="row">
          <a className="btn" href={`${API_BASE}/api/sample/invoices.csv`} download><Icon name="download" /> Sample CSV</a>
          <button className="btn" onClick={loadSample} disabled={busy}>{busy ? <Spinner /> : <Icon name="sparkle" />} Try with sample data</button>
          {hasData && <button className="btn danger" onClick={clearAll} disabled={busy}><Icon name="trash" /> Clear data</button>}
        </div>
      </div>

      <div className="grid2" style={{ alignItems: "start" }}>
        <div className="card">
          <div className="card-head">
            <h2>Upload a CSV</h2>
            <Seg value={kind} onChange={setKind} options={[{ value: "invoices", label: "Invoices" }, { value: "bank", label: "Bank statement" }]} />
          </div>
          <div className="card-pad stack">
            <div className={`drop ${over ? "over" : ""}`} onClick={() => fileRef.current?.click()} onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)} onDrop={onDrop} role="button" tabIndex={0}
              onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && fileRef.current?.click()}>
              {busy ? <Spinner /> : <Icon name="upload" size={20} />}
              <div style={{ marginTop: 8, color: "var(--text)", fontWeight: 500 }}>Drop a CSV here, or click to browse</div>
              <div className="hint" style={{ marginTop: 4 }}>
                {kind === "invoices" ? "Needs: customer, due date, amount. Optional: balance, status, paid date, invoice number." : "Needs: date, and either debit/credit columns or an amount column."}
              </div>
              <input ref={fileRef} type="file" accept=".csv,text/csv" hidden onChange={(e) => { const f = e.target.files?.[0]; if (f) upload(f); e.target.value = ""; }} />
            </div>
            <p className="hint">Common headers, Indian date formats (dd/mm/yyyy) and amounts like ₹1,25,000 are understood. Re-uploading the same file never creates duplicates.</p>
            {result && (
              <div className="callout info stack" style={{ gap: 6 }}>
                <b>{result.imported} rows imported{result.error_count ? `, ${result.error_count} need attention` : ""}.</b>
                {result.errors.length > 0 && (
                  <ul style={{ margin: 0, paddingLeft: 18 }} className="sub">
                    {result.errors.slice(0, 6).map((e, i) => <li key={i}>{e.row ? `Row ${e.row}: ` : ""}{e.error}</li>)}
                    {result.errors.length > 6 && <li>and {result.errors.length - 6} more</li>}
                  </ul>
                )}
              </div>
            )}
          </div>
        </div>

        <div className="stack">
          <div className="card">
            <div className="card-head"><h2>Accounting software</h2></div>
            <div className="stack" style={{ gap: 0 }}>
              <SourceRow tone="sky" name="Zoho Books" desc="Live sync of invoices and payment dates, read-only."
                right={!conns.data?.zoho_configured ? <Chip>Not configured</Chip> : zoho ? (
                  <div className="row"><Chip tone="mint">Connected</Chip><button className="btn sm" onClick={() => sync(zoho.id)} disabled={syncing}>{syncing ? <Spinner /> : <Icon name="refresh" size={14} />} Sync</button></div>
                ) : <button className="btn sm primary" onClick={connectZoho}><Icon name="link" size={14} /> Connect</button>}
                note={zoho?.last_sync_at ? `Last sync ${dateLabel(zoho.last_sync_at.slice(0, 10), true)}` : !conns.data?.zoho_configured ? "Add ZOHO_CLIENT_ID and ZOHO_CLIENT_SECRET to the server environment." : undefined} />
              <SourceRow tone="aqua" name="TallyPrime" desc="Needs a small local bridge on the machine running Tally." right={<Chip>Planned</Chip>} />
              <SourceRow tone="mint" name="Bank feeds (Account Aggregator)" desc="Consent-based bank data via a licensed partner." right={<Chip>Planned</Chip>} last />
            </div>
          </div>
        </div>
      </div>

      <div className="card">
        <div className="card-head">
          <h2>Invoices {conns.data ? <span className="sub">· {conns.data.invoice_count} total</span> : null}</h2>
          <Seg value={filter} onChange={setFilter} options={[{ value: "open", label: "Open" }, { value: "paid", label: "Paid" }, { value: "all", label: "All" }]} />
        </div>
        {invoices.loading ? (
          <div className="card-pad stack">{[0, 1, 2, 3].map((i) => <Skeleton key={i} h={18} />)}</div>
        ) : !hasData || !invoices.data?.length ? (
          <Empty title="No invoices yet" action={<button className="btn primary" onClick={loadSample}><Icon name="sparkle" /> Load sample data</button>}>
            Upload a CSV above or connect Zoho Books. You can also try the product with sample data.
          </Empty>
        ) : (
          <div style={{ overflowX: "auto" }}>
            <table className="t">
              <thead><tr><th>Invoice</th><th>Customer</th><th>Due</th><th className="num">Amount</th><th className="num">Balance</th><th>Status</th></tr></thead>
              <tbody>
                {invoices.data.slice(0, 100).map((i) => (
                  <tr key={i.id}>
                    <td className="mono">{i.number}</td>
                    <td>{i.customer}</td>
                    <td>{dateLabel(i.due_date, true)}</td>
                    <td className="num">{inr(i.amount)}</td>
                    <td className="num">{inr(i.balance)}</td>
                    <td>{i.status === "paid" ? <Chip tone="mint">Paid</Chip> : i.days_overdue > 0 ? <Chip tone="rose">{i.days_overdue}d overdue</Chip> : <Chip tone="sky">Open</Chip>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
      {hasData && <div className="row" style={{ justifyContent: "flex-end" }}><button className="btn primary" onClick={() => go("obligations")}>Next: obligations <Icon name="check" size={14} /></button></div>}
    </>
  );
}

function SourceRow({ tone, name, desc, right, note, last }: { tone: "sky" | "aqua" | "mint"; name: string; desc: string; right: React.ReactNode; note?: string; last?: boolean }) {
  return (
    <div className="row between" style={{ padding: "14px 20px", borderBottom: last ? 0 : "1px solid var(--border)", gap: 14 }}>
      <div className="row" style={{ alignItems: "flex-start", gap: 12 }}>
        <span style={{ width: 8, height: 8, borderRadius: 3, background: `var(--${tone})`, marginTop: 7 }} />
        <div><b style={{ fontWeight: 550 }}>{name}</b><div className="sub">{desc}</div>{note && <div className="hint" style={{ marginTop: 2 }}>{note}</div>}</div>
      </div>
      {right}
    </div>
  );
}