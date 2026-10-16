import { useSyncExternalStore } from "react";
import { api } from "./api";

export type RunSummary = {
  id: string; status: string; run_at: string | null; as_of: string; horizon: number; confidence?: string; error?: string;
  cases?: Record<"base" | "stressed" | "severe", { crisis_date: string | null; funding_gap: number }>;
};
type State = { runs: RunSummary[]; selectedId: string | null; loaded: boolean };

let state: State = { runs: [], selectedId: null, loaded: false };
const subs = new Set<() => void>();
const set = (patch: Partial<State>) => { state = { ...state, ...patch }; subs.forEach((f) => f()); };

/** Forecast history shared by the sidebar and the Overview page. */
export const runsStore = {
  async refresh() {
    try { set({ runs: await api<RunSummary[]>("/forecast/runs?limit=30", { quiet: true }), loaded: true }); } catch { set({ loaded: true }); }
  },
  select(id: string | null) { set({ selectedId: id }); },
  async remove(id: string, withData = false) {
    await api(`/forecast/runs/${id}${withData ? "?with_data=true" : ""}`, { method: "DELETE" });
    if (state.selectedId === id || withData) set({ selectedId: null });
    await runsStore.refresh();
    // Every page re-reads its data, so nothing deleted stays on screen.
    window.dispatchEvent(new Event("cashlight:data"));
  },
  reset() { state = { runs: [], selectedId: null, loaded: false }; subs.forEach((f) => f()); },
};

export function useRuns(): State {
  return useSyncExternalStore((f) => { subs.add(f); return () => { subs.delete(f); }; }, () => state);
}

export function runWhen(iso: string | null): string {
  if (!iso) return "";
  const d = new Date(/Z$|[+-]\d\d:?\d\d$/.test(iso) ? iso : iso + "Z");
  return d.toLocaleString("en-IN", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });
}

/** Confirm, then delete a forecast with its financing search and approval drafts. When it is the only forecast,
 *  also offers to clear the uploaded invoices and obligations. Returns true when something was deleted. */
export async function deleteForecastFlow(id: string, toast: (m: string, k?: "" | "ok" | "err") => void): Promise<boolean> {
  if (!window.confirm("Delete this forecast?\n\nIts financing search and the approval drafts made from it are deleted too. This cannot be undone.")) return false;
  const last = state.runs.filter((r) => r.id !== id).length === 0;
  const withData = last && window.confirm("This is the only forecast.\n\nAlso clear the uploaded invoices and obligations, so the workspace starts empty?\n\nOK = clear everything. Cancel = keep the invoices and obligations.");
  try {
    await runsStore.remove(id, withData);
    toast(withData ? "Forecast, data and obligations deleted" : "Forecast deleted", "ok");
    return true;
  } catch (e: any) {
    toast(e.message, "err");
    return false;
  }
}