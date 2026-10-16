/** Indian-style money formatting: lakh / crore. */
export function inr(n: number | null | undefined, opts: { short?: boolean } = {}): string {
  if (n === null || n === undefined || Number.isNaN(n)) return "–";
  const sign = n < 0 ? "−" : "";
  const a = Math.abs(n);
  if (opts.short) {
    if (a >= 1e7) return `${sign}₹${trim(a / 1e7)} Cr`;
    if (a >= 1e5) return `${sign}₹${trim(a / 1e5)} L`;
    if (a >= 1e3) return `${sign}₹${trim(a / 1e3)}k`;
    return `${sign}₹${Math.round(a)}`;
  }
  return `${sign}₹${new Intl.NumberFormat("en-IN", { maximumFractionDigits: 0 }).format(Math.round(a))}`;
}
function trim(x: number): string {
  return x >= 100 ? x.toFixed(0) : x >= 10 ? x.toFixed(1).replace(/\.0$/, "") : x.toFixed(2).replace(/0$/, "").replace(/\.0$/, "");
}

export function dateLabel(iso: string | null | undefined, withYear = false): string {
  if (!iso) return "–";
  const d = new Date(iso + (iso.length === 10 ? "T00:00:00" : ""));
  return d.toLocaleDateString("en-IN", { day: "numeric", month: "short", ...(withYear ? { year: "numeric" } : {}) });
}

export function addDays(iso: string, n: number): string {
  const d = new Date(iso + "T00:00:00");
  d.setDate(d.getDate() + n);
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${d.getFullYear()}-${m}-${day}`;
}

export function daysUntil(iso: string | null | undefined): number | null {
  if (!iso) return null;
  const t = new Date();
  t.setHours(0, 0, 0, 0);
  return Math.round((new Date(iso + "T00:00:00").getTime() - t.getTime()) / 86400000);
}
