import { useState } from "react";
import { api } from "../api";
import { Chip, Empty, Icon, Skeleton, Spinner, useAsync, useToast, Tone } from "../components/ui";

export type Draft = { id: string; type: string; to: string | null; subject: string; body: string; status: string; approved_by: string | null; approved_at: string | null; created_at: string | null };
const STATUS: Record<string, [string, Tone]> = { pending: ["Needs your approval", "peach"], approved: ["Approved", "mint"], sent: ["Sent", "sky"], rejected: ["Rejected", "rose"] };
const KIND: Record<string, string> = { collection_reminder: "Payment reminder", financing_enquiry: "Financing enquiry" };

export default function Approvals({ onCount }: { onCount: (n: number) => void }) {
  const toast = useToast();
  const list = useAsync<Draft[]>(async () => {
    const d = await api<Draft[]>("/actions");
    onCount(d.filter((x) => x.status === "pending").length);
    return d;
  }, []);
  const [open, setOpen] = useState<string | null>(null);

  return (
    <>
      <div>
        <h1 className="page-title">Approvals</h1>
        <p className="page-sub">Cashlight only drafts. Nothing leaves until you approve it here, and every approval is logged.</p>
      </div>
      {list.loading ? <div className="stack"><Skeleton h={64} /><Skeleton h={64} /></div> : !list.data?.length ? (
        <div className="card"><Empty title="No drafts yet">Drafts appear when you click “Remind” on an invoice or “Draft enquiry” on a financing option.</Empty></div>
      ) : (
        <div className="stack" style={{ gap: 12 }}>
          {list.data.map((d) => <DraftCard key={d.id} d={d} open={open === d.id} onToggle={() => setOpen(open === d.id ? null : d.id)} onChanged={list.reload} toast={toast} />)}
        </div>
      )}
    </>
  );
}

function DraftCard({ d, open, onToggle, onChanged, toast }: { d: Draft; open: boolean; onToggle: () => void; onChanged: () => void; toast: (m: string, k?: "ok" | "err" | "") => void }) {
  const [body, setBody] = useState(d.body);
  const [to, setTo] = useState(d.to || "");
  const [busy, setBusy] = useState<"" | "approve" | "reject">("");
  const [copied, setCopied] = useState(false);
  const [st, tone] = STATUS[d.status] || [d.status, ""];
  const final = d.status === "sent" || d.status === "rejected";

  async function approve() {
    setBusy("approve");
    try {
      const r = await api<Draft & { note: string; sent: boolean }>(`/actions/${d.id}/approve`, { body: { body, to: to || null } });
      toast(r.note, "ok");
      onChanged();
    } catch (e: any) {
      toast(e.message, "err");
    } finally {
      setBusy("");
    }
  }
  async function reject() {
    setBusy("reject");
    try {
      await api(`/actions/${d.id}/reject`, { body: {} });
      onChanged();
    } catch (e: any) {
      toast(e.message, "err");
    } finally {
      setBusy("");
    }
  }
  async function copy() {
    try {
      await navigator.clipboard.writeText(`Subject: ${d.subject}\n\n${body}`);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      toast("Could not copy. Select the text and copy it manually.", "err");
    }
  }

  return (
    <div className="card">
      <div className="card-head" style={{ cursor: "pointer", borderBottom: open ? undefined : 0 }} onClick={onToggle}>
        <div className="row" style={{ gap: 12 }}>
          <Chip tone={tone as Tone}>{st}</Chip>
          <div><b style={{ fontWeight: 550 }}>{d.subject}</b><div className="sub">{KIND[d.type] || d.type}{d.to ? ` · to ${d.to}` : ""}</div></div>
        </div>
        <span className="sub">{open ? "Hide" : "Review"}</span>
      </div>
      {open && (
        <div className="card-pad stack">
          <div className="field"><label htmlFor={`to-${d.id}`}>Recipient email</label><input id={`to-${d.id}`} className="input" type="email" value={to} disabled={final} onChange={(e) => setTo(e.target.value)} placeholder="name@company.com (optional if you will send it yourself)" /></div>
          <div className="field"><label htmlFor={`b-${d.id}`}>Message</label><textarea id={`b-${d.id}`} className="textarea" value={body} disabled={final} onChange={(e) => setBody(e.target.value)} /></div>
          {d.approved_by && <p className="hint">Approved by {d.approved_by}{d.approved_at ? ` on ${new Date(d.approved_at).toLocaleString("en-IN")}` : ""}.</p>}
          <div className="row">
            {!final && <button className="btn primary" onClick={approve} disabled={!!busy}>{busy === "approve" ? <Spinner /> : <Icon name="check" />} {d.status === "approved" ? "Approve again" : "Approve"}</button>}
            {!final && <button className="btn danger" onClick={reject} disabled={!!busy}>{busy === "reject" ? <Spinner /> : <Icon name="x" />} Reject</button>}
            <button className="btn ghost" onClick={copy}><Icon name="file" /> {copied ? "Copied" : "Copy text"}</button>
          </div>
        </div>
      )}
    </div>
  );
}
