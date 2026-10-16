// Thin fetch wrapper. The session token lives in localStorage (wrapped: storage can be unavailable).

// Empty in local development (Vite proxies /api). In production, set VITE_API_URL to the Render backend URL.
export const API_BASE: string = (((import.meta as any).env?.VITE_API_URL as string | undefined) ?? "").replace(/\/+$/, "");

const KEY = "cashlight.session";

export type Session = { token: string; email: string; org: Org };
export type Org = { id: string; name: string; currency: string; country: string; min_cash_buffer: number; opening_cash: number };

export function loadSession(): Session | null {
  try {
    const raw = localStorage.getItem(KEY);
    return raw ? (JSON.parse(raw) as Session) : null;
  } catch {
    return null;
  }
}
export function saveSession(s: Session | null) {
  try {
    if (s) localStorage.setItem(KEY, JSON.stringify(s));
    else localStorage.removeItem(KEY);
  } catch {
    /* ignore */
  }
}

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

let onUnauthorized: () => void = () => {};
export function setUnauthorizedHandler(fn: () => void) {
  onUnauthorized = fn;
}

function detail(body: any, fallback: string): string {
  const d = body?.detail;
  if (typeof d === "string") return d;
  if (Array.isArray(d)) return d.map((e) => `${(e.loc || []).slice(1).join(".")}: ${e.msg}`).join("; ");
  return fallback;
}

// In-flight request counter: drives the thin activity bar at the top of the app so the UI never looks frozen.
let inflight = 0;
const listeners = new Set<(n: number) => void>();
export function subscribeActivity(fn: (n: number) => void): () => void {
  listeners.add(fn);
  fn(inflight);
  return () => { listeners.delete(fn); };
}
function bump(d: number) {
  inflight = Math.max(0, inflight + d);
  listeners.forEach((f) => f(inflight));
}

export async function api<T = any>(path: string, opts: { method?: string; body?: unknown; form?: FormData; quiet?: boolean } = {}): Promise<T> {
  if (!opts.quiet) bump(1);
  try {
    return await request<T>(path, opts);
  } finally {
    if (!opts.quiet) bump(-1);
  }
}

async function request<T>(path: string, opts: { method?: string; body?: unknown; form?: FormData }): Promise<T> {
  const headers: Record<string, string> = {};
  const s = loadSession();
  if (s) headers.Authorization = `Bearer ${s.token}`;
  let body: BodyInit | undefined;
  if (opts.form) body = opts.form;
  else if (opts.body !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(opts.body);
  }
  let res: Response;
  try {
    res = await fetch(`${API_BASE}/api${path}`, { method: opts.method || (body ? "POST" : "GET"), headers, body });
  } catch {
    throw new ApiError(0, "Cannot reach the server. Is the backend running on port 8000?");
  }
  const text = await res.text();
  let data: any = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = null;
  }
  if (res.status === 401 && s && !path.startsWith("/auth/")) onUnauthorized();
  if (!res.ok) throw new ApiError(res.status, detail(data, `Request failed (${res.status})`));
  return data as T;
}

/** Poll a run until it is done or failed. */
export async function poll<T extends { status: string }>(
  fetcher: () => Promise<T>, tries = 90, everyMs = 700, onUpdate?: (r: T) => void,
): Promise<T> {
  bump(1); // a long-running job keeps the activity bar moving between polls
  try {
    for (let i = 0; i < tries; i++) {
      const r = await fetcher();
      onUpdate?.(r);
      if (r.status === "done" || r.status === "failed") return r;
      await new Promise((res) => setTimeout(res, everyMs));
    }
  } finally {
    bump(-1);
  }
  throw new ApiError(0, "This is taking longer than expected. Check back in a moment.");
}