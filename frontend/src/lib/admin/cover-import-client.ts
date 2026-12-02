/**
 * Thin client for the cover-import admin API (FastAPI).
 *
 * The dashboard is a client component; the signed admin token lives in
 * `sessionStorage` for the tab only and is sent as `X-Admin-Token`. The
 * service-role key never leaves the backend. When the API answers 401 the
 * token is dropped so the page shows the sign-in form again.
 */
import { API_BASE } from "@/lib/utils";

const TOKEN_KEY = "allied_cover_import_token";

export type CoverImportStatus =
  | "Pending"
  | "Validating"
  | "Searching Source"
  | "Match Found"
  | "ISBN Verified"
  | "Image Downloaded"
  | "Image Uploaded"
  | "Database Updated"
  | "Needs Manual Review"
  | "Not Found"
  | "Failed"
  | "Skipped";

export type JobCounts = Record<string, number>;

export type CoverImportJob = {
  id: string;
  label: string;
  filename: string | null;
  status:
    | "preview"
    | "running"
    | "paused"
    | "interrupted"
    | "completed"
    | "cancelled"
    | "failed";
  params: Record<string, unknown>;
  total: number;
  processed: number;
  succeeded: number;
  needs_review: number;
  not_found: number;
  failed: number;
  skipped: number;
  cursor_line: number;
  error: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  counts?: JobCounts;
};

export type CoverImportItem = {
  id: string;
  job_id: string;
  line_number: number;
  code: string | null;
  isbn: string | null;
  title: string | null;
  author: string | null;
  publishers: string | null;
  year: string | null;
  binding: string | null;
  web_link: string | null;
  source_domain: string | null;
  status: CoverImportStatus;
  stage_detail: string | null;
  verification: string | null;
  review_reason: string | null;
  error_message: string | null;
  book_id: string | null;
  book_title: string | null;
  book_author: string | null;
  book_isbn: string | null;
  matched_by: string | null;
  match_note: string | null;
  previous_cover_url: string | null;
  previous_cover_source: string | null;
  product_title: string | null;
  product_author: string | null;
  product_publisher: string | null;
  product_year: string | null;
  product_binding: string | null;
  product_isbn: string | null;
  product_asin: string | null;
  product_url: string | null;
  product_image_url: string | null;
  match_via: string | null;
  candidates: string | null;
  image_width: number | null;
  image_height: number | null;
  image_bytes: number | null;
  uploaded_path: string | null;
  new_cover_url: string | null;
  attempts: number;
  history: Array<{ at: string; status: string | null; detail: string | null }> | null;
  processed_at: string | null;
};

export type CoverImportConfig = {
  batch_size: number;
  request_delay_seconds: number;
  max_attempts: number;
  block_cooldown_minutes: number;
  google_assist: boolean;
  google_assisted_auto_approve: boolean;
  reuse_search_cache: boolean;
  statuses: CoverImportStatus[];
};

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  const token = getToken();
  if (token) headers.set("X-Admin-Token", token);
  if (init.body && !(init.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const res = await fetch(`${API_BASE}/admin/cover-import${path}`, { ...init, headers });
  if (res.status === 401) {
    setToken(null);
    throw new ApiError(401, "Session expired — sign in again");
  }
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = await res.json();
      detail =
        typeof body?.detail === "string" ? body.detail : JSON.stringify(body?.detail ?? body);
    } catch {
      detail = (await res.text()) || detail;
    }
    throw new ApiError(res.status, detail);
  }
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

export async function login(password: string) {
  const data = await request<{ token: string; expires_at: number; hours: number }>("/auth", {
    method: "POST",
    body: JSON.stringify({ password }),
  });
  setToken(data.token);
  return data;
}

export function logout() {
  setToken(null);
}

export const coverImportApi = {
  config: () => request<CoverImportConfig>("/config"),

  upload: (
    file: File,
    label: string,
    batchSize: number,
    opts: { requestDelay?: number; onlyMissingAmazon?: boolean; skippedDomains?: string } = {}
  ) => {
    const body = new FormData();
    body.append("file", file);
    body.append("label", label);
    if (batchSize > 0) body.append("batch_size", String(batchSize));
    if (opts.requestDelay && opts.requestDelay > 0) {
      body.append("request_delay", String(opts.requestDelay));
    }
    body.append("only_missing_amazon", String(opts.onlyMissingAmazon ?? true));
    if (opts.skippedDomains) body.append("skipped_domains", opts.skippedDomains);
    return request<CoverImportJob>("/jobs", { method: "POST", body });
  },

  jobs: (limit = 25) => request<{ jobs: CoverImportJob[] }>(`/jobs?limit=${limit}`),
  job: (id: string) => request<CoverImportJob>(`/jobs/${id}`),
  start: (id: string, resume = false) =>
    request<CoverImportJob>(`/jobs/${id}/start${resume ? "?resume=true" : ""}`, { method: "POST" }),
  pause: (id: string) => request<CoverImportJob>(`/jobs/${id}/pause`, { method: "POST" }),
  cancel: (id: string) => request<CoverImportJob>(`/jobs/${id}/cancel`, { method: "POST" }),

  items: (
    id: string,
    opts: { status?: string; q?: string; limit?: number; offset?: number } = {}
  ) => {
    const params = new URLSearchParams();
    if (opts.status) params.set("status", opts.status);
    if (opts.q) params.set("q", opts.q);
    params.set("limit", String(opts.limit ?? 24));
    params.set("offset", String(opts.offset ?? 0));
    return request<{ items: CoverImportItem[]; total: number }>(`/jobs/${id}/items?${params}`);
  },

  item: (itemId: string) => request<CoverImportItem>(`/items/${itemId}`),

  review: (itemId: string, action: "approve" | "reject" | "skip" | "retry", note?: string) =>
    request<CoverImportItem>(`/items/${itemId}/review`, {
      method: "POST",
      body: JSON.stringify({ action, note: note || null }),
    }),

  sources: () => request<SourceStatus>("/sources"),

  /** Manual cover upload — the final fallback for a single book. */
  manualCover: (file: File, opts: { code: string; isbn: string; itemId?: string; note?: string }) => {
    const body = new FormData();
    body.append("file", file);
    body.append("code", opts.code);
    body.append("isbn", opts.isbn);
    if (opts.itemId) body.append("item_id", opts.itemId);
    if (opts.note) body.append("note", opts.note);
    return request<{
      cover_image_url: string;
      cover_source: string;
      code: string;
      isbn: string;
      width: number;
      height: number;
      previous_cover_url: string | null;
    }>("/manual-cover", { method: "POST", body });
  },

  /** The report needs the token header, so fetch it and save a blob. */
  downloadReport: async (id: string) => {
    const token = getToken();
    const res = await fetch(`${API_BASE}/admin/cover-import/jobs/${id}/report.csv`, {
      headers: token ? { "X-Admin-Token": token } : {},
    });
    if (!res.ok) throw new ApiError(res.status, "The report could not be downloaded");
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `cover-import-${id.slice(0, 8)}.csv`;
    anchor.click();
    URL.revokeObjectURL(url);
  },
};


export type SourceStatus = {
  enabled: boolean;
  /** The source tried first on every row that carries a WEB LINK. */
  primary: string;
  primary_enabled: boolean;
  /** Verified fallbacks, in the order tried after Amazon. */
  fallbacks: string[];
  /** primary + fallbacks — the true contact order (kept for older consumers). */
  order: string[];
  google: {
    enabled: boolean;
    key_configured: boolean;
    quota_exhausted: boolean;
    cool_down_seconds: number;
    /** Application-wide daily budget (migration 010); absent before it runs. */
    shared_daily?: {
      day: string;
      limit: number;
      requests: number;
      remaining: number;
      scope: string;
      available: boolean;
    };
  };
  open_library: { enabled: boolean; in_order?: boolean };
  amazon_creators: {
    enabled: boolean;
    eligibility_confirmed: boolean;
    credentials_configured: boolean;
    note: string;
  };
};

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

export function getToken(): string | null {
  if (typeof window === "undefined") return null;
  try {
    return window.sessionStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

export function setToken(token: string | null) {
  try {
    if (token) window.sessionStorage.setItem(TOKEN_KEY, token);
    else window.sessionStorage.removeItem(TOKEN_KEY);
  } catch {
    /* storage disabled — the session simply won't survive a reload */
  }
}
