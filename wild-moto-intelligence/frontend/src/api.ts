// Typed client for the local Wild Moto Intelligence API (same origin, /api).

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const res = await fetch(`/api${path}`, {
    method,
    headers: body !== undefined ? { "Content-Type": "application/json" } : undefined,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  if (res.status === 204) return undefined as T;
  const type = res.headers.get("content-type") || "";
  const payload = type.includes("application/json") ? await res.json() : await res.text();
  if (!res.ok) {
    let msg = typeof payload === "string" ? payload : payload?.detail;
    if (Array.isArray(msg)) msg = msg.map((d: { msg?: string; loc?: unknown[] }) => `${(d.loc || []).slice(1).join(".")}: ${d.msg}`).join("; ");
    throw new ApiError(res.status, msg || `Request failed (HTTP ${res.status})`);
  }
  return payload as T;
}

export const api = {
  get: <T>(p: string) => request<T>("GET", p),
  post: <T>(p: string, b?: unknown) => request<T>("POST", p, b ?? {}),
  patch: <T>(p: string, b: unknown) => request<T>("PATCH", p, b),
  put: <T>(p: string, b: unknown) => request<T>("PUT", p, b),
  del: <T>(p: string) => request<T>("DELETE", p),
  text: async (p: string) => {
    const res = await fetch(`/api${p}`);
    const t = await res.text();
    if (!res.ok) {
      try { throw new ApiError(res.status, JSON.parse(t).detail); } catch (e) { if (e instanceof ApiError) throw e; throw new ApiError(res.status, t); }
    }
    return t;
  },
};

export function qs(params: Record<string, string | number | boolean | null | undefined | string[]>): string {
  const u = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v === undefined || v === null || v === "" || v === false) continue;
    if (Array.isArray(v)) v.forEach((x) => u.append(k, x));
    else u.set(k, String(v));
  }
  const s = u.toString();
  return s ? `?${s}` : "";
}

// ---------- Types (mirror backend serializers) ----------

export type Health = "never" | "healthy" | "warning" | "error" | "blocked" | "disabled";

export interface Manufacturer {
  id: number; slug: string; name: string; country: string | null; website_url: string | null;
  allowed_domains: string[]; active: boolean; notes: string | null;
  source_count?: number; sources_with_errors?: number; model_count?: number; open_findings?: number;
  last_scan_at?: string | null; sources?: Source[];
}

export interface Source {
  id: number; manufacturer_id: number; manufacturer_name: string | null; name: string; url: string;
  market: string; source_type: string; adapter: string; config: Record<string, unknown>; enabled: boolean;
  schedule_hours: number; verified: boolean; verified_at: string | null; verification_note: string | null;
  extraction_method: string | null; health: Health; last_scan_at: string | null; last_success_at: string | null;
  last_change_at: string | null; last_error: string | null; consecutive_failures: number;
  next_scan_at: string | null; baseline_established: boolean; running: boolean;
  item_counts?: Record<string, number>; snapshot_count?: number; open_findings?: number;
}

export interface Scan {
  id: number; source_id: number; source_name: string | null; manufacturer_name: string | null; trigger: string;
  status: string; started_at: string; finished_at: string | null; duration_ms: number | null;
  http_status: number | null; requests_made: number; bytes_downloaded: number; items_found: number;
  changes_detected: number; findings_created: number; snapshot_id: number | null; error_type: string | null;
  error_message: string | null; log?: string[]; findings?: Finding[];
}

export interface Evidence { rule: string; detail: string }

export interface Finding {
  id: number; source_id: number; source_name: string | null; scan_id: number | null; manufacturer_id: number;
  manufacturer_name: string | null; model_id: number | null; model_name: string | null; model_year: number | null;
  category: string; category_label: string; title: string; field: string | null; previous_value: string | null;
  new_value: string | null; source_url: string; item_url: string | null; detected_at: string;
  published_at: string | null; uk_relevance: string; confidence: "high" | "medium" | "low"; evidence: Evidence[];
  review_status: "new" | "reviewed" | "actioned" | "dismissed"; reviewed_at: string | null; review_note: string | null;
  snapshot_id: number | null; previous_snapshot_id: number | null; source_market: string | null;
}

export interface SnapshotDoc { id: number; url: string; final_url: string; http_status: number; content_type: string | null; raw_size: number; raw_sha256: string; fetched_at: string }
export interface Snapshot {
  id: number; source_id: number; scan_id: number | null; version: number; created_at: string; content_hash: string;
  item_count: number; documents: SnapshotDoc[]; normalised_text?: string; items?: ExtractedItem[];
}
export interface ExtractedItem {
  key: string; item_type: string; title: string; url: string | null; model_name: string | null;
  model_year: number | null; model_year_evidence: string | null; published_at: string | null; data: Record<string, unknown>;
}
export interface SourceItem {
  id: number; source_id: number; item_key: string; item_type: string; title: string; url: string | null;
  model_name: string | null; model_year: number | null; published_at: string | null; data: Record<string, unknown>;
  status: string; missing_count: number; first_seen_at: string; last_seen_at: string; model_id: number | null;
}

export interface ModelSummary {
  id: number; manufacturer_id: number; manufacturer_name: string; name: string; slug: string; category: string | null;
  official_url: string | null; uk_price_text: string | null; latest_model_year: number | null; status: string;
  first_seen_at: string; last_seen_at: string; open_findings: number; spec_count: number; aliases: string[];
}
export interface SpecRow {
  id: number; group: string | null; field: string; field_key: string; value: string; value_num: number | null;
  unit: string | null; model_year: number | null; source_id: number; source_name: string; source_url: string;
  source_market: string; observed_at: string; snapshot_id: number | null;
}
export interface ModelDetail extends ModelSummary {
  years: { year: number; evidence: string | null; source_id: number | null; first_seen_at: string }[];
  colours: { name: string; model_year: number | null; active: boolean; source_name: string | null; first_seen_at: string; last_seen_at: string }[];
  specs: SpecRow[];
  spec_history: { field: string; group: string | null; value: string; model_year: number | null; source_name: string; observed_at: string }[];
  listings: (SourceItem & { source_name: string })[];
  findings: Finding[];
}

export interface Dealership {
  id: number; name: string; website_url: string; domain: string; brands: string[]; categories: string[];
  crawl_paths: string[]; max_pages: number; monitoring_enabled: boolean; last_audit_at: string | null;
  notes: string | null; created_at: string; updated_at: string;
}

export interface AiUsage {
  enabled: boolean; provider: string; model: string; monthly_budget_usd: number; month_start: string;
  month_spend_usd: number; remaining_budget_usd: number; cost_is_estimate: boolean;
  by_model: { provider: string; model: string; requests: number; input_tokens: number; output_tokens: number; cost_usd: number }[];
  requests_this_month: number; keys_configured: Record<string, boolean>; secret_store: string;
  generation_available: boolean; generation_note: string;
}

export interface Overview {
  manufacturers: { total: number; monitored: number };
  sources: { total: number; enabled: number; by_health: Partial<Record<Health, number>> };
  findings: { open: number; open_by_category: Record<string, number>; open_by_confidence: Record<string, number>; total: number };
  models: number; dealerships: number;
  scans: { total: number; last_finished_at: string | null; errors_last_24h: number; running: number[] };
  recent_scans: Scan[]; recent_findings: Finding[];
  scheduler: { running: boolean; jobs: { id: string; name: string; next_run_at: string | null }[] };
  ai: AiUsage;
}

export interface Paged<T> { items: T[]; total: number }

export interface AdapterInfo {
  key: string; label: string; description: string; default_source_type: string; expects_items: boolean;
  version_on: string; config_help: Record<string, string>;
}
