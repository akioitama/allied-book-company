"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { cn } from "@/lib/utils";
import {
  ApiError,
  coverImportApi,
  getToken,
  login,
  logout,
  type CoverImportConfig,
  type CoverImportItem,
  type CoverImportJob,
  type SourceStatus,
} from "@/lib/admin/cover-import-client";

const PAGE_SIZE = 12;
const POLL_MS = 3000;

const STATUS_STYLE: Record<string, string> = {
  Pending: "border-brass bg-white text-ink-soft",
  Validating: "border-brass bg-brass-light text-forest",
  "Searching Source": "border-brass bg-brass-light text-forest",
  "Match Found": "border-oxblood bg-mist text-oxblood",
  "ISBN Verified": "border-forest bg-mist text-forest",
  "Image Downloaded": "border-forest bg-mist text-forest",
  "Image Uploaded": "border-forest bg-mist text-forest",
  "Database Updated": "border-forest bg-forest text-white",
  "Needs Manual Review": "border-oxblood bg-oxblood text-white",
  "Not Found": "border-ink-soft bg-white text-ink-soft",
  Failed: "border-oxblood bg-white text-oxblood",
  Skipped: "border-brass bg-white text-ink-soft",
};

type Banner = { tone: "info" | "error" | "success"; text: string } | null;

export function CoverImportDashboard() {
  const [authed, setAuthed] = useState<boolean | null>(null);
  const [password, setPassword] = useState("");
  const [config, setConfig] = useState<CoverImportConfig | null>(null);
  const [banner, setBanner] = useState<Banner>(null);

  const [job, setJob] = useState<CoverImportJob | null>(null);
  const [jobs, setJobs] = useState<CoverImportJob[]>([]);
  const [items, setItems] = useState<CoverImportItem[]>([]);
  const [itemTotal, setItemTotal] = useState(0);
  const [statusFilter, setStatusFilter] = useState<string>("");
  const [query, setQuery] = useState("");
  const [offset, setOffset] = useState(0);
  const [busy, setBusy] = useState<string | null>(null);
  const [expanded, setExpanded] = useState<string | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [label, setLabel] = useState("");
  const [paceSeconds, setPaceSeconds] = useState(0);
  const [onlyMissing, setOnlyMissing] = useState(true);
  const [sources, setSources] = useState<SourceStatus | null>(null);
  const pollRef = useRef<number | null>(null);

  const fail = useCallback((err: unknown) => {
    if (err instanceof ApiError && err.status === 401) {
      setAuthed(false);
      setBanner({ tone: "error", text: "Session ended. Sign in again." });
      return;
    }
    setBanner({ tone: "error", text: err instanceof Error ? err.message : String(err) });
  }, []);

  const loadJob = useCallback(
    async (id: string) => {
      const next = await coverImportApi.job(id);
      setJob(next);
      return next;
    },
    []
  );

  const loadItems = useCallback(
    async (id: string, opts: { status?: string; q?: string; offset?: number } = {}) => {
      const data = await coverImportApi.items(id, {
        status: opts.status ?? "",
        q: opts.q ?? "",
        limit: PAGE_SIZE,
        offset: opts.offset ?? 0,
      });
      setItems(data.items);
      setItemTotal(data.total);
    },
    []
  );

  const loadJobs = useCallback(async () => {
    const data = await coverImportApi.jobs(20);
    setJobs(data.jobs);
    return data.jobs;
  }, []);

  // Restore a session on mount.
  useEffect(() => {
    if (!getToken()) {
      setAuthed(false);
      return;
    }
    (async () => {
      try {
        const cfg = await coverImportApi.config();
        setConfig(cfg);
        coverImportApi
          .sources()
          .then(setSources)
          .catch(() => setSources(null));
        const list = await loadJobs();
        setAuthed(true);
        const active = list.find((j) => j.status === "running") ?? list[0];
        if (active) {
          setJob(active);
          await loadItems(active.id);
        }
      } catch (err) {
        if (err instanceof ApiError && err.status === 401) setAuthed(false);
        else fail(err);
      }
    })();
  }, [fail, loadItems, loadJobs]);

  // Live progress: poll the job (not the item list) while it runs.
  useEffect(() => {
    const id = job?.id;
    const status = job?.status;
    if (!authed || !id || status !== "running") {
      if (pollRef.current) window.clearInterval(pollRef.current);
      pollRef.current = null;
      return;
    }
    pollRef.current = window.setInterval(async () => {
      try {
        await loadJob(id);
      } catch {
        /* transient network hiccup — the next tick retries */
      }
    }, POLL_MS);
    return () => {
      if (pollRef.current) window.clearInterval(pollRef.current);
      pollRef.current = null;
    };
  }, [authed, job?.id, job?.status, loadJob]);


  // ---- actions -----------------------------------------------------------
  async function onSignIn(event: React.FormEvent) {
    event.preventDefault();
    setBusy("login");
    try {
      await login(password);
      setPassword("");
      const cfg = await coverImportApi.config();
      setConfig(cfg);
      coverImportApi
        .sources()
        .then(setSources)
        .catch(() => setSources(null));
      const list = await loadJobs();
      setAuthed(true);
      const active = list.find((j) => j.status === "running") ?? list[0];
      if (active) {
        setJob(active);
        await loadItems(active.id);
      }
      setBanner({ tone: "success", text: "Signed in." });
    } catch (err) {
      fail(err);
    } finally {
      setBusy(null);
    }
  }

  async function onUpload(event: React.FormEvent) {
    event.preventDefault();
    if (!file) return;
    setBusy("upload");
    try {
      const created = await coverImportApi.upload(
        file,
        label,
        config?.batch_size ?? 0,
        {
          requestDelay: paceSeconds > 0 ? paceSeconds : undefined,
          onlyMissingAmazon: onlyMissing,
        }
      );
      setJob(created);
      setOffset(0);
      setStatusFilter("");
      setQuery("");
      await loadItems(created.id);
      await loadJobs();
      setFile(null);
      setLabel("");
      setBanner({
        tone: "success",
        text: `Read ${created.total} rows. Review the preview, then press “Start processing”.`,
      });
    } catch (err) {
      fail(err);
    } finally {
      setBusy(null);
    }
  }

  async function onJobAction(action: "start" | "resume" | "pause" | "cancel") {
    if (!job) return;
    setBusy(action);
    try {
      if (action === "start") await coverImportApi.start(job.id);
      else if (action === "resume") await coverImportApi.start(job.id, true);
      else if (action === "pause") await coverImportApi.pause(job.id);
      else await coverImportApi.cancel(job.id);
      await loadJob(job.id);
      await loadJobs();
    } catch (err) {
      fail(err);
    } finally {
      setBusy(null);
    }
  }

  async function refreshList(next: { status?: string; q?: string; offset?: number } = {}) {
    if (!job) return;
    const status = next.status ?? statusFilter;
    const q = next.q ?? query;
    const off = next.offset ?? offset;
    try {
      await loadItems(job.id, { status, q, offset: off });
      setOffset(off);
      await loadJob(job.id);
    } catch (err) {
      fail(err);
    }
  }

  async function onReview(item: CoverImportItem, action: "approve" | "reject" | "skip" | "retry") {
    setBusy(`${item.id}:${action}`);
    try {
      await coverImportApi.review(item.id, action);
      await refreshList();
      await loadJobs();
    } catch (err) {
      fail(err);
    } finally {
      setBusy(null);
    }
  }

  async function onSelectJob(next: CoverImportJob) {
    setJob(next);
    setOffset(0);
    setStatusFilter("");
    setQuery("");
    setExpanded(null);
    try {
      await loadItems(next.id);
    } catch (err) {
      fail(err);
    }
  }

  const counts = job?.counts ?? {};
  const done = counts.done ?? job?.processed ?? 0;
  const progress = job && job.total > 0 ? Math.round((done / job.total) * 100) : 0;

  // ---- render ------------------------------------------------------------
  if (authed === null) {
    return <p className="py-16 text-center font-body text-ink-soft">Checking session…</p>;
  }

  if (!authed) {
    return (
      <div className="mx-auto max-w-md py-10">
        <form onSubmit={onSignIn} className="map-panel space-y-5 p-7">
          <div>
            <p className="eyebrow">Restricted</p>
            <h1 className="mt-2 font-display text-3xl text-ink">Cover import</h1>
            <p className="mt-2 font-body text-sm text-ink-soft">
              Sign in with the admin password (ADMIN_PASSWORD on the API) to upload the
              stock sheet and review Amazon covers.
            </p>
          </div>
          <label className="block">
            <span className="label-caps text-[0.65rem] text-ink-soft">Admin password</span>
            <input
              type="password"
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              autoComplete="current-password"
              className="mt-1 w-full border border-brass bg-white px-3 py-2.5 font-body text-sm"
              required
            />
          </label>
          <button type="submit" className="btn-primary w-full" disabled={busy === "login"}>
            {busy === "login" ? "Signing in…" : "Sign in"}
          </button>
          {banner && <BannerLine banner={banner} />}
        </form>
      </div>
    );
  }

  return (
    <div className="space-y-8 pb-16">
      <header className="flex flex-wrap items-end justify-between gap-4 border-b border-brass pb-5">
        <div>
          <p className="eyebrow">Admin · Cover import</p>
          <h1 className="mt-2 font-display text-4xl text-ink">Cover retrieval</h1>
          <p className="mt-2 max-w-2xl font-body text-sm text-ink-soft">
            Upload the stock sheet, check the preview, then start the job. Each row is looked
            up by its <strong>ISBN</strong> — first on the marketplace named in its{" "}
            <strong>WEB LINK</strong>, then on Google Books, then Open Library — and only a
            listing whose ISBN matches is used. Only the cover field is written back (matched
            by <strong>CODE</strong>); anything uncertain waits for review.
          </p>
        </div>
        <button
          type="button"
          className="btn-ghost"
          onClick={() => {
            logout();
            setAuthed(false);
            setJob(null);
          }}
        >
          Sign out
        </button>
      </header>

      {banner && <BannerLine banner={banner} />}

      {config && (
        <p className="font-label text-[0.68rem] uppercase tracking-[0.14em] text-ink-soft">
          Batch {config.batch_size} · {config.request_delay_seconds}s between marketplace
          requests · up to {config.max_attempts} attempts · pause{" "}
          {config.block_cooldown_minutes} min after a bot challenge · Amazon search{" "}
          {config.reuse_search_cache ? "cached per ISBN" : "always fresh"} · Google locate{" "}
          {config.google_assist ? "on" : "off"}
        </p>
      )}

      <SourcesStrip sources={sources} />

      <UploadPanel
        file={file}
        label={label}
        busy={busy === "upload"}
        onFile={setFile}
        onLabel={setLabel}
        paceSeconds={paceSeconds}
        onPace={setPaceSeconds}
        onlyMissing={onlyMissing}
        onOnlyMissing={setOnlyMissing}
        defaultPace={config?.request_delay_seconds ?? 0}
        onSubmit={onUpload}
      />

      {job && (
        <>
          <ProgressPanel
            job={job}
            counts={counts}
            progress={progress}
            done={done}
            busy={busy}
            onAction={onJobAction}
            onReport={() => coverImportApi.downloadReport(job.id).catch(fail)}
          />
          <ItemsPanel
            job={job}
            items={items}
            total={itemTotal}
            offset={offset}
            pageSize={PAGE_SIZE}
            statusFilter={statusFilter}
            query={query}
            busy={busy}
            expanded={expanded}
            onExpand={setExpanded}
            onFilter={(status) => {
              setStatusFilter(status);
              void refreshList({ status, offset: 0 });
            }}
            onQuery={(value) => setQuery(value)}
            onSearch={() => void refreshList({ offset: 0 })}
            onPage={(next) => void refreshList({ offset: next })}
            onReview={onReview}
            onManualDone={(url) => {
              setBanner({ tone: "success", text: `Manual cover applied: ${url}` });
              void refreshList();
            }}
            onManualError={(message) => setBanner({ tone: "error", text: message })}
          />
        </>
      )}

      <JobsPanel jobs={jobs} currentId={job?.id ?? null} onSelect={onSelectJob} />
    </div>
  );
}

type UploadProps = {
  file: File | null;
  label: string;
  busy: boolean;
  paceSeconds: number;
  onPace: (value: number) => void;
  onlyMissing: boolean;
  onOnlyMissing: (value: boolean) => void;
  defaultPace: number;
  onFile: (file: File | null) => void;
  onLabel: (label: string) => void;
  onSubmit: (event: React.FormEvent) => void;
};

function UploadPanel({
  file,
  label,
  busy,
  paceSeconds,
  onPace,
  onlyMissing,
  onOnlyMissing,
  defaultPace,
  onFile,
  onLabel,
  onSubmit,
}: UploadProps) {
  return (
    <section className="map-panel p-6">
      <h2 className="font-display text-2xl text-ink">1 · Upload the stock sheet</h2>
      <p className="mt-1 font-body text-sm text-ink-soft">
        CSV or Excel with the usual headers (CATEGORY, SUBJECT, CODE, ISBN, AUTHOR, TITLE,
        BINDING, YEAR, PUBLISHERS, CUR, LIST PRICE, CONVERSION, QTY, WEB LINK). The file is
        read exactly as supplied — ISBN and CODE stay text, nothing is rearranged.
      </p>
      <form onSubmit={onSubmit} className="mt-4 grid gap-4 md:grid-cols-[2fr_1fr_auto]">
        <label className="block">
          <span className="label-caps text-[0.65rem] text-ink-soft">File</span>
          <input
            type="file"
            accept=".csv,.tsv,.txt,.xlsx,.xls"
            onChange={(event) => onFile(event.target.files?.[0] ?? null)}
            className="mt-1 w-full border border-brass bg-white px-3 py-2 font-body text-sm file:mr-3 file:border-0 file:bg-mist file:px-3 file:py-1 file:font-label file:text-xs file:uppercase"
            required
          />
        </label>
        <label className="block">
          <span className="label-caps text-[0.65rem] text-ink-soft">Job label (optional)</span>
          <input
            value={label}
            onChange={(event) => onLabel(event.target.value)}
            placeholder="Website list 04-11-2026"
            className="mt-1 w-full border border-brass bg-white px-3 py-2 font-body text-sm"
          />
        </label>
        <div className="flex items-end">
          <button type="submit" className="btn-primary whitespace-nowrap" disabled={!file || busy}>
            {busy ? "Reading…" : "Upload & preview"}
          </button>
        </div>
      </form>
      <div className="mt-4 grid gap-3 md:grid-cols-2">
        <label className="flex items-start gap-2 font-body text-sm text-ink">
          <input
            type="checkbox"
            checked={onlyMissing}
            onChange={(event) => onOnlyMissing(event.target.checked)}
            className="mt-1"
          />
          <span>
            Only books that still need a marketplace cover
            <span className="block font-label text-[0.6rem] uppercase tracking-[0.12em] text-ink-soft">
              Skips rows whose cover already comes from the marketplace for that ISBN — saves
              requests on large sheets
            </span>
          </span>
        </label>
        <label className="font-body text-sm text-ink">
          <span className="label-caps text-[0.6rem] text-ink-soft">
            Seconds between marketplace requests
          </span>
          <input
            type="number"
            min={0.5}
            max={15}
            step={0.5}
            value={paceSeconds || defaultPace || 2.5}
            onChange={(event) => onPace(Number(event.target.value))}
            className="mt-1 w-28 border border-brass bg-white px-3 py-1.5"
          />
        </label>
      </div>
    </section>
  );
}

type ProgressProps = {
  job: CoverImportJob;
  counts: Record<string, number>;
  progress: number;
  done: number;
  busy: string | null;
  onAction: (action: "start" | "resume" | "pause" | "cancel") => void;
  onReport: () => void;
};

function ProgressPanel({ job, counts, progress, done, busy, onAction, onReport }: ProgressProps) {
  return (
    <section className="map-panel p-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h2 className="font-display text-2xl text-ink">2 · Processing</h2>
          <p className="mt-1 font-body text-sm text-ink-soft">
            {job.label}
            {job.filename ? ` · ${job.filename}` : ""} ·{" "}
            <span className="font-label uppercase tracking-[0.12em]">{job.status}</span>
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          {job.status === "preview" && (
            <button type="button" className="btn-primary" onClick={() => onAction("start")} disabled={busy === "start"}>
              {busy === "start" ? "Starting…" : "Start processing"}
            </button>
          )}
          {["interrupted", "paused"].includes(job.status) && (
            <button type="button" className="btn-primary" onClick={() => onAction("resume")} disabled={busy === "resume"}>
              {busy === "resume" ? "Resuming…" : "Resume"}
            </button>
          )}
          {job.status === "running" && (
            <button type="button" className="btn-ghost" onClick={() => onAction("pause")} disabled={busy === "pause"}>
              Pause
            </button>
          )}
          {!["completed", "cancelled"].includes(job.status) && (
            <button type="button" className="btn-ghost" onClick={() => onAction("cancel")} disabled={busy === "cancel"}>
              Cancel
            </button>
          )}
          <button type="button" className="btn-ghost" onClick={onReport}>
            Download report (CSV)
          </button>
        </div>
      </div>

      <div className="mt-5 h-2 w-full bg-brass-light">
        <div
          className="h-2 bg-oxblood transition-all"
          style={{ width: `${Math.min(100, Math.max(0, progress))}%` }}
        />
      </div>
      <p className="mt-1 font-label text-[0.65rem] uppercase tracking-[0.14em] text-ink-soft">
        {done} of {job.total} handled · last CSV line {job.cursor_line}
      </p>
      {job.error && (
        <p className="mt-2 border-l-2 border-oxblood pl-3 font-body text-sm text-oxblood">
          {job.error}
        </p>
      )}

      <dl className="mt-5 grid grid-cols-2 gap-3 md:grid-cols-4 xl:grid-cols-7">
        <Tile label="Total" value={job.total} />
        <Tile label="Processed" value={done} />
        <Tile label="Updated" value={counts["Database Updated"] ?? 0} accent />
        <Tile label="Pending" value={counts.Pending ?? 0} />
        <Tile label="Manual review" value={counts["Needs Manual Review"] ?? 0} />
        <Tile label="Not found" value={counts["Not Found"] ?? 0} />
        <Tile label="Failed" value={counts.Failed ?? 0} />
      </dl>
    </section>
  );
}


function Tile({ label, value, accent }: { label: string; value: number; accent?: boolean }) {
  return (
    <div
      className={cn(
        "border px-4 py-3",
        accent ? "border-forest bg-forest text-white" : "border-brass bg-white"
      )}
    >
      <dt
        className={cn(
          "font-label text-[0.6rem] uppercase tracking-[0.16em]",
          accent ? "text-brass-light" : "text-ink-soft"
        )}
      >
        {label}
      </dt>
      <dd className="mt-1 font-display text-2xl">{value}</dd>
    </div>
  );
}

function SourcesStrip({ sources }: { sources: SourceStatus | null }) {
  if (!sources) return null;
  const google = sources.google;
  // Real execution order: the marketplace named in WEB LINK runs first on
  // every row that has one; the fallbacks run only after it yields nothing.
  const items: Array<{ name: string; state: string; ok: boolean }> = [
    {
      name: "Amazon (WEB LINK)",
      state: "primary — marketplace pages",
      ok: true,
    },
    {
      name: "Amazon Creators API",
      state: sources.amazon_creators.enabled
        ? sources.amazon_creators.credentials_configured
          ? "enabled"
          : "enabled, credentials missing"
        : "not eligible — not used",
      ok: sources.amazon_creators.enabled,
    },
    {
      name: "Google Books",
      state: !google.enabled
        ? "disabled"
        : google.key_configured
          ? google.quota_exhausted
            ? `quota exceeded (rest ${google.cool_down_seconds}s)`
            : google.shared_daily?.available
              ? `fallback — ${google.shared_daily.remaining}/${google.shared_daily.limit} left today`
              : "fallback — ready"
          : "no API key",
      ok: google.enabled && google.key_configured && !google.quota_exhausted,
    },
    {
      name: "Open Library",
      state: sources.open_library.enabled ? "enabled" : "off (terms not confirmed)",
      ok: sources.open_library.enabled,
    },
    { name: "Manual upload", state: "available on any row", ok: true },
  ];
  return (
    <section className="border border-brass bg-white px-4 py-3">
      <p className="label-caps text-[0.6rem] text-ink-soft">
        Cover sources, in order of priority
      </p>
      <ul className="mt-2 flex flex-wrap gap-x-6 gap-y-1 font-body text-sm">
        {items.map((item, index) => (
          <li key={item.name} className="flex items-center gap-2">
            <span className="font-label text-[0.6rem] text-ink-soft">{index + 1}.</span>
            <span className={item.ok ? "text-forest" : "text-ink-soft"}>{item.name}</span>
            <span className="font-label text-[0.58rem] uppercase tracking-[0.12em] text-ink-soft">
              {item.state}
            </span>
          </li>
        ))}
      </ul>
      {!google.key_configured && (
        <p className="mt-2 border-l-2 border-oxblood pl-3 font-body text-xs text-oxblood">
          Google Books is idle until GOOGLE_BOOKS_API_KEY is set on the API — without a key it
          answers HTTP 429, so it is reported as unavailable rather than counted as “not found”.
        </p>
      )}
    </section>
  );
}

function ManualUpload({
  item,
  onDone,
  onError,
}: {
  item: CoverImportItem;
  onDone: (url: string) => void;
  onError: (message: string) => void;
}) {
  const [file, setFile] = useState<File | null>(null);
  const [confirmCode, setConfirmCode] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const code = item.code || "";
  const isbn = item.isbn || "";
  const armed = file !== null && confirmCode.trim().toUpperCase() === code.toUpperCase() && Boolean(isbn);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (!file || !armed) return;
    setBusy(true);
    try {
      const result = await coverImportApi.manualCover(file, {
        code,
        isbn,
        itemId: item.id,
        note: note || undefined,
      });
      setFile(null);
      setConfirmCode("");
      setNote("");
      onDone(result.cover_image_url);
    } catch (err) {
      onError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="mt-4 border border-brass bg-white p-4">
      <p className="label-caps text-[0.6rem] text-ink-soft">Last resort · manual cover upload</p>
      <p className="mt-1 font-body text-xs text-ink-soft">
        For a book no source could supply. The image is validated and stored exactly like a
        retrieved cover, and only this book’s cover is changed.
      </p>
      <div className="mt-2 grid gap-2 sm:grid-cols-2">
        <label className="block">
          <span className="label-caps text-[0.58rem] text-ink-soft">Cover image (JPG/PNG/WebP)</span>
          <input
            type="file"
            accept="image/jpeg,image/png,image/webp"
            onChange={(event) => setFile(event.target.files?.[0] ?? null)}
            className="mt-1 w-full border border-brass px-2 py-1 font-body text-xs"
          />
        </label>
        <label className="block">
          <span className="label-caps text-[0.58rem] text-ink-soft">
            Type CODE <strong>{code || "—"}</strong> to confirm
          </span>
          <input
            value={confirmCode}
            onChange={(event) => setConfirmCode(event.target.value)}
            placeholder={code}
            className="mt-1 w-full border border-brass px-2 py-1 font-body text-xs"
          />
        </label>
      </div>
      <div className="mt-2 flex flex-wrap items-end gap-2">
        <label className="block flex-1">
          <span className="label-caps text-[0.58rem] text-ink-soft">Note (optional)</span>
          <input
            value={note}
            onChange={(event) => setNote(event.target.value)}
            className="mt-1 w-full border border-brass px-2 py-1 font-body text-xs"
          />
        </label>
        <button type="submit" className="btn-primary" disabled={!armed || busy}>
          {busy ? "Uploading…" : "Upload cover"}
        </button>
      </div>
      {!isbn && (
        <p className="mt-2 font-body text-xs text-oxblood">
          This row has no ISBN, so a manual upload is refused.
        </p>
      )}
    </form>
  );
}

function BannerLine({ banner }: { banner: { tone: "info" | "error" | "success"; text: string } }) {
  return (
    <p
      className={cn(
        "border-l-4 px-4 py-2 font-body text-sm",
        banner.tone === "error" && "border-oxblood bg-white text-oxblood",
        banner.tone === "success" && "border-forest bg-white text-forest",
        banner.tone === "info" && "border-brass bg-white text-ink-soft"
      )}
      role={banner.tone === "error" ? "alert" : "status"}
    >
      {banner.text}
    </p>
  );
}

type ItemsProps = {
  job: CoverImportJob;
  items: CoverImportItem[];
  total: number;
  offset: number;
  pageSize: number;
  statusFilter: string;
  query: string;
  busy: string | null;
  expanded: string | null;
  onExpand: (id: string | null) => void;
  onFilter: (status: string) => void;
  onQuery: (value: string) => void;
  onSearch: () => void;
  onPage: (offset: number) => void;
  onReview: (item: CoverImportItem, action: "approve" | "reject" | "skip" | "retry") => void;
  onManualDone: (url: string) => void;
  onManualError: (message: string) => void;
};

function ItemsPanel({
  items,
  total,
  offset,
  pageSize,
  statusFilter,
  query,
  busy,
  expanded,
  onExpand,
  onFilter,
  onQuery,
  onSearch,
  onPage,
  onReview,
  onManualDone,
  onManualError,
}: ItemsProps) {
  const filters = useMemo(
    () => [
      "",
      "Needs Manual Review",
      "Database Updated",
      "Not Found",
      "Failed",
      "Pending",
      "Skipped",
    ],
    []
  );
  return (
    <section className="map-panel p-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="font-display text-2xl text-ink">3 · Books & review</h2>
          <p className="mt-1 font-body text-sm text-ink-soft">
            {total} rows. Open a row to compare the current cover with the one found on the
            source platform.
          </p>
        </div>
        <form
          onSubmit={(event) => {
            event.preventDefault();
            onSearch();
          }}
          className="flex gap-2"
        >
          <input
            value={query}
            onChange={(event) => onQuery(event.target.value)}
            placeholder="CODE, ISBN or title"
            className="border border-brass bg-white px-3 py-2 font-body text-sm"
          />
          <button type="submit" className="btn-ghost">
            Search
          </button>
        </form>
      </div>

      <div className="mt-4 flex flex-wrap gap-2">
        {filters.map((value) => (
          <button
            key={value || "all"}
            type="button"
            onClick={() => onFilter(value)}
            className={cn(
              "label-caps border px-3 py-1.5 text-[0.6rem]",
              statusFilter === value
                ? "border-oxblood bg-oxblood text-white"
                : "border-brass bg-white text-ink-soft hover:border-oxblood"
            )}
          >
            {value || "All"}
          </button>
        ))}
      </div>

      <ul className="mt-5 divide-y divide-brass border border-brass bg-white">
        {items.length === 0 && (
          <li className="px-5 py-8 text-center font-body text-sm text-ink-soft">
            Nothing here yet.
          </li>
        )}
        {items.map((item) => (
          <ItemRow
            key={item.id}
            item={item}
            busy={busy}
            open={expanded === item.id}
            onToggle={() => onExpand(expanded === item.id ? null : item.id)}
            onReview={onReview}
            onManualDone={onManualDone}
            onManualError={onManualError}
          />
        ))}
      </ul>

      <div className="mt-4 flex items-center justify-between font-label text-[0.65rem] uppercase tracking-[0.14em] text-ink-soft">
        <button
          type="button"
          className="btn-ghost"
          disabled={offset === 0}
          onClick={() => onPage(Math.max(0, offset - pageSize))}
        >
          Previous
        </button>
        <span>
          {offset + 1}–{Math.min(offset + pageSize, total)} of {total}
        </span>
        <button
          type="button"
          className="btn-ghost"
          disabled={offset + pageSize >= total}
          onClick={() => onPage(offset + pageSize)}
        >
          Next
        </button>
      </div>
    </section>
  );
}


type ItemRowProps = {
  item: CoverImportItem;
  busy: string | null;
  open: boolean;
  onToggle: () => void;
  onReview: (item: CoverImportItem, action: "approve" | "reject" | "skip" | "retry") => void;
  onManualDone: (url: string) => void;
  onManualError: (message: string) => void;
};

function ItemRow({
  item,
  busy,
  open,
  onToggle,
  onReview,
  onManualDone,
  onManualError,
}: ItemRowProps) {
  const reviewable =
    item.status === "Needs Manual Review" || item.status === "Failed" || item.status === "Not Found";
  const isbnOk = (item.verification || "").startsWith("isbn_verified");
  const canApprove =
    reviewable && isbnOk && Boolean(item.product_image_url) && Boolean(item.book_id);
  const candidates = useMemo(() => {
    if (!item.candidates) return [] as Array<{ asin: string; title: string; url: string }>;
    try {
      const parsed = JSON.parse(item.candidates);
      return Array.isArray(parsed) ? parsed : [];
    } catch {
      return [];
    }
  }, [item.candidates]);

  return (
    <li>
      <button
        type="button"
        onClick={onToggle}
        className="flex w-full items-center gap-4 px-4 py-3 text-left hover:bg-mist"
        aria-expanded={open}
      >
        <span className="w-16 shrink-0 font-label text-xs uppercase tracking-[0.1em] text-ink-soft">
          {item.code || "—"}
        </span>
        <span className="min-w-0 flex-1">
          <span className="block truncate font-body text-sm text-ink">{item.title || "—"}</span>
          <span className="block truncate font-label text-[0.62rem] uppercase tracking-[0.12em] text-ink-soft">
            {item.isbn || "no ISBN"} · {item.source_domain || "no source"} ·{" "}
            {item.product_title ? `→ ${item.product_title}` : "no source listing"}
          </span>
        </span>
        <span
          className={cn(
            "shrink-0 border px-2 py-1 font-label text-[0.58rem] uppercase tracking-[0.12em]",
            STATUS_STYLE[item.status] ?? "border-brass bg-white text-ink-soft"
          )}
        >
          {item.status}
        </span>
        <span aria-hidden className="text-ink-soft">
          {open ? "▾" : "▸"}
        </span>
      </button>

      {open && (
        <div className="border-t border-brass bg-mist/60 px-4 py-5">
          <CoverPair item={item} />
          <dl className="mt-5 grid gap-x-6 gap-y-2 font-body text-sm md:grid-cols-2">
            <Detail label="Stock CODE" value={item.code} />
            <Detail label="ISBN (stock sheet)" value={item.isbn} />
            <Detail label="Source platform" value={item.source_domain} />
            <Detail label="Match route" value={item.match_via} />
            <Detail label="Retrieved product title" value={item.product_title} />
            <Detail label="Retrieved ISBN" value={item.product_isbn} />
            <Detail
              label="Retrieved publisher / year"
              value={[item.product_publisher, item.product_year].filter(Boolean).join(" · ")}
            />
            <Detail label="ISBN verification" value={item.verification} />
            <Detail
              label="Inventory record"
              value={
                item.book_id
                  ? `${item.book_title || ""} (matched by ${item.matched_by || "?"})`
                  : "not found"
              }
            />
            <Detail label="Stage" value={item.stage_detail} />
          </dl>
          {item.review_reason && (
            <p className="mt-3 border-l-2 border-oxblood pl-3 font-body text-sm text-oxblood">
              {item.review_reason}
            </p>
          )}
          {item.error_message && item.status === "Failed" && (
            <p className="mt-2 font-body text-sm text-oxblood">{item.error_message}</p>
          )}
          {candidates.length > 1 && (
            <div className="mt-3">
              <p className="label-caps text-[0.6rem] text-ink-soft">Other listings for this ISBN</p>
              <ul className="mt-1 space-y-1 font-body text-xs text-ink-soft">
                {candidates.slice(0, 5).map((c) => (
                  <li key={c.asin}>
                    <a
                      href={c.url}
                      target="_blank"
                      rel="noreferrer"
                      className="underline decoration-brass"
                    >
                      {c.title || c.asin}
                    </a>
                  </li>
                ))}
              </ul>
            </div>
          )}
          <History item={item} />
          <SourcesTried item={item} />
          <ReviewButtons item={item} busy={busy} canApprove={canApprove} isbnOk={isbnOk} onReview={onReview} />
          <ManualUpload item={item} onDone={onManualDone} onError={onManualError} />
        </div>
      )}
    </li>
  );
}


/** The before/after comparison the brief asks for (§13). */
function CoverPair({ item }: { item: CoverImportItem }) {
  const before = item.previous_cover_url || "";
  const after = item.new_cover_url || item.product_image_url || "";
  return (
    <div className="grid gap-4 sm:grid-cols-2">
      <figure>
        <figcaption className="label-caps mb-2 text-[0.6rem] text-ink-soft">
          Existing website cover
        </figcaption>
        <div className="flex h-64 items-center justify-center border border-brass bg-white">
          {before ? (
            // External storage/Google/OL hosts — a plain <img> keeps next.config
            // untouched for this admin-only route.
            // eslint-disable-next-line @next/next/no-img-element
            <img
              src={before}
              alt={`Current cover of ${item.title || item.code}`}
              className="max-h-60 max-w-full object-contain"
            />
          ) : (
            <span className="font-body text-sm text-ink-soft">No cover stored</span>
          )}
        </div>
        {item.previous_cover_source && (
          <p className="mt-1 font-label text-[0.58rem] uppercase tracking-[0.12em] text-ink-soft">
            source: {item.previous_cover_source}
          </p>
        )}
      </figure>
      <figure>
        <figcaption className="label-caps mb-2 text-[0.6rem] text-oxblood">
          Retrieved source cover
        </figcaption>
        <div className="flex h-64 items-center justify-center border border-oxblood bg-white">
          {after ? (
            // eslint-disable-next-line @next/next/no-img-element
            <img
              src={after}
              alt={`Cover found on ${item.source_domain || "the source platform"}`}
              className="max-h-60 max-w-full object-contain"
              referrerPolicy="no-referrer"
            />
          ) : (
            <span className="font-body text-sm text-ink-soft">Nothing retrieved</span>
          )}
        </div>
        {item.product_url && (
          <a
            href={item.product_url}
            target="_blank"
            rel="noreferrer"
            className="mt-1 inline-block font-label text-[0.58rem] uppercase tracking-[0.12em] text-oxblood underline decoration-brass"
          >
            Open the source listing
          </a>
        )}
      </figure>
    </div>
  );
}

function detailValue(value?: string | null): string {
  return value || "—";
}

function SourcesTried({ item }: { item: CoverImportItem }) {
  const list = useMemo(() => {
    if (!item.candidates) return [] as Array<{ source?: string; label?: string; state?: string; detail?: string }>;
    try {
      const parsed = JSON.parse(item.candidates);
      return Array.isArray(parsed)
        ? (parsed as Array<{ source?: string; label?: string; state?: string; detail?: string }>)
        : [];
    } catch {
      return [];
    }
  }, [item.candidates]);
  if (!list.length) return null;
  return (
    <div className="mt-3">
      <p className="label-caps text-[0.6rem] text-ink-soft">Sources tried</p>
      <ul className="mt-1 space-y-0.5 font-body text-xs text-ink-soft">
        {list.map((entry, index) => (
          <li key={`${entry.source}-${index}`}>
            <span className="font-label text-[0.58rem] uppercase tracking-[0.1em]">
              {entry.label || entry.source}
            </span>{" "}
            — {entry.state}
            {entry.detail ? ` (${entry.detail})` : ""}
          </li>
        ))}
      </ul>
    </div>
  );
}

function Detail({ label, value }: { label: string; value?: string | null }) {
  return (
    <div className="flex gap-2">
      <dt className="w-44 shrink-0 font-label text-[0.6rem] uppercase tracking-[0.12em] text-ink-soft">
        {label}
      </dt>
      <dd className="min-w-0 break-words text-ink">{detailValue(value)}</dd>
    </div>
  );
}

function History({ item }: { item: CoverImportItem }) {
  if (!item.history || item.history.length === 0) return null;
  return (
    <details className="mt-3">
      <summary className="cursor-pointer font-label text-[0.6rem] uppercase tracking-[0.14em] text-ink-soft">
        Processing history ({item.history.length})
      </summary>
      <ol className="mt-2 space-y-1 font-body text-xs text-ink-soft">
        {item.history.slice(-12).map((entry, index) => (
          <li key={`${entry.at}-${index}`}>
            <span className="font-label text-[0.58rem] uppercase">{entry.status}</span>{" "}
            {entry.detail} <span className="opacity-60">· {entry.at}</span>
          </li>
        ))}
      </ol>
    </details>
  );
}


type ReviewProps = {
  item: CoverImportItem;
  busy: string | null;
  canApprove: boolean;
  isbnOk: boolean;
  onReview: (item: CoverImportItem, action: "approve" | "reject" | "skip" | "retry") => void;
};

function ReviewButtons({ item, busy, canApprove, isbnOk, onReview }: ReviewProps) {
  const reviewable = ["Needs Manual Review", "Failed", "Not Found"].includes(item.status);
  return (
    <div>
      <div className="mt-4 flex flex-wrap gap-2">
        {canApprove && (
          <button
            type="button"
            className="btn-primary"
            disabled={busy === `${item.id}:approve`}
            onClick={() => onReview(item, "approve")}
          >
            {busy === `${item.id}:approve` ? "Applying…" : "Approve replacement"}
          </button>
        )}
        {reviewable && (
          <button
            type="button"
            className="btn-ghost"
            disabled={busy === `${item.id}:reject`}
            onClick={() => onReview(item, "reject")}
          >
            Reject
          </button>
        )}
        {!["Skipped", "Database Updated"].includes(item.status) && (
          <button
            type="button"
            className="btn-ghost"
            disabled={busy === `${item.id}:skip`}
            onClick={() => onReview(item, "skip")}
          >
            Skip
          </button>
        )}
        {item.status !== "Database Updated" && (
          <button
            type="button"
            className="btn-ghost"
            disabled={busy === `${item.id}:retry`}
            onClick={() => onReview(item, "retry")}
          >
            Retry search
          </button>
        )}
      </div>
      {reviewable && !isbnOk && (
        <p className="mt-2 font-body text-xs text-ink-soft">
          Approve stays disabled while the ISBN is unverified — an ISBN mismatch is never
          applied automatically.
        </p>
      )}
    </div>
  );
}

type JobsProps = {
  jobs: CoverImportJob[];
  currentId: string | null;
  onSelect: (job: CoverImportJob) => void;
};

function JobsPanel({ jobs, currentId, onSelect }: JobsProps) {
  if (jobs.length === 0) return null;
  return (
    <section className="map-panel p-6">
      <h2 className="font-display text-2xl text-ink">Recent jobs</h2>
      <ul className="mt-3 divide-y divide-brass border border-brass bg-white">
        {jobs.map((entry) => (
          <li key={entry.id}>
            <button
              type="button"
              onClick={() => onSelect(entry)}
              className={cn(
                "flex w-full flex-wrap items-center justify-between gap-2 px-4 py-2.5 text-left font-body text-sm hover:bg-mist",
                entry.id === currentId && "bg-mist"
              )}
            >
              <span className="min-w-0 truncate">
                {entry.label || entry.filename || entry.id.slice(0, 8)}
                <span className="ml-2 font-label text-[0.58rem] uppercase tracking-[0.12em] text-ink-soft">
                  {new Date(entry.created_at).toLocaleString()}
                </span>
              </span>
              <span className="font-label text-[0.6rem] uppercase tracking-[0.12em] text-ink-soft">
                {entry.status} · {entry.processed}/{entry.total}
              </span>
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}
