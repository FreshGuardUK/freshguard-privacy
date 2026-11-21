import { Fragment, useEffect, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BadgeCheck, ChevronDown, ChevronRight, Download, ExternalLink, FlaskConical, Play, Plus, Power } from "lucide-react";
import {
  api, qs, type AdapterInfo, type Manufacturer, type Paged, type Scan, type Snapshot, type Source, type SourceItem,
} from "../api";
import {
  Callout, Card, Empty, ErrorBox, HealthStatus, Loading, PageHead, ScanStatus, Tabs, errMsg, useToast,
} from "../components";
import { SOURCE_TYPE_LABELS, fmtBytes, fmtDate, fmtDateTime, fmtDuration, fmtNum, fmtRelative, hostOf } from "../format";
import { DiffBlock } from "./Intelligence";

export function useScanSource() {
  const qc = useQueryClient();
  const toast = useToast();
  return useMutation({
    mutationFn: ({ id, force }: { id: number; force?: boolean }) =>
      api.post<{ queued: boolean; message: string }>(`/sources/${id}/scan${force ? "?force_full=true" : ""}`),
    onSuccess: (r) => { toast(r.message, !r.queued); qc.invalidateQueries(); },
    onError: (e) => toast(errMsg(e), true),
  });
}

export default function Sources() {
  const navigate = useNavigate();
  const [adding, setAdding] = useState(false);
  const { data, error, isLoading } = useQuery({
    queryKey: ["sources"], queryFn: () => api.get<Source[]>("/sources"),
    refetchInterval: (q) => (q.state.data?.some((s) => s.running) ? 3000 : 20000),
  });
  const scan = useScanSource();
  return (
    <>
      <PageHead
        title="Source Library"
        lede="Every monitored official URL with its provenance, extraction method and health. Sources are only added after their URLs are verified."
        actions={<button className="btn primary" onClick={() => setAdding((a) => !a)}><Plus size={15} aria-hidden /> Add source</button>}
      />
      {adding && <div style={{ marginBottom: 16 }}><AddSourceForm onDone={() => setAdding(false)} /></div>}
      {error ? <ErrorBox error={error} /> : isLoading ? <Loading /> : (
        <Card flush>
          <div className="table-wrap">
            <table className="data">
              <thead>
                <tr><th>Source</th><th>Type</th><th>Market</th><th>Extraction</th><th>Health</th><th>Last success</th><th>Next scan</th><th /></tr>
              </thead>
              <tbody>
                {data!.map((s) => (
                  <tr key={s.id} className="clickable" onClick={() => navigate(`/sources/${s.id}`)}>
                    <td style={{ maxWidth: 360 }}>
                      <div className="cell-title">{s.name}</div>
                      <div className="cell-sub">{s.manufacturer_name} · {hostOf(s.url)} {s.verified ? <span title={`Verified ${fmtDate(s.verified_at)}`}>· <BadgeCheck size={12} /> verified</span> : "· unverified"}</div>
                    </td>
                    <td className="small">{SOURCE_TYPE_LABELS[s.source_type] ?? s.source_type}</td>
                    <td><span className="badge">{s.market}</span></td>
                    <td className="small mono">{s.adapter}</td>
                    <td><HealthStatus health={s.enabled ? s.health : "disabled"} running={s.running} title={s.last_error ?? undefined} /></td>
                    <td className="small muted" title={fmtDateTime(s.last_success_at)}>{fmtRelative(s.last_success_at)}</td>
                    <td className="small muted" title={fmtDateTime(s.next_scan_at)}>{s.enabled ? (s.next_scan_at ? fmtRelative(s.next_scan_at) : "due") : "—"}</td>
                    <td onClick={(e) => e.stopPropagation()}>
                      <button className="btn sm" disabled={s.running || !s.enabled || scan.isPending} onClick={() => scan.mutate({ id: s.id })}>
                        <Play size={13} aria-hidden /> Scan
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}
    </>
  );
}

type Tab = "overview" | "scans" | "versions" | "items";

export function SourceDetail() {
  const { id } = useParams();
  const [params, setParams] = useSearchParams();
  const tab = (params.get("tab") as Tab) || "overview";
  const qc = useQueryClient();
  const toast = useToast();
  const { data: s, error, isLoading } = useQuery({
    queryKey: ["source", id], queryFn: () => api.get<Source>(`/sources/${id}`),
    refetchInterval: (q) => (q.state.data?.running ? 2500 : 15000),
  });
  const scan = useScanSource();
  const toggle = useMutation({
    mutationFn: (enabled: boolean) => api.patch<Source>(`/sources/${id}`, { enabled }),
    onSuccess: () => qc.invalidateQueries(), onError: (e) => toast(errMsg(e), true),
  });
  const [test, setTest] = useState<null | { ok: boolean; items_found?: number; sample?: { title: string; model_year: number | null; url: string | null }[]; log: string[]; error?: string; warning?: string | null }>(null);
  const runTest = useMutation({
    mutationFn: () => api.post<typeof test>(`/sources/${id}/test`),
    onSuccess: (r) => setTest(r), onError: (e) => toast(errMsg(e), true),
  });
  const verify = useMutation({
    mutationFn: () => api.post<Source>(`/sources/${id}/verify`),
    onSuccess: () => { toast("Marked as verified"); qc.invalidateQueries(); }, onError: (e) => toast(errMsg(e), true),
  });

  if (isLoading) return <Loading />;
  if (error || !s) return <ErrorBox error={error} />;
  const setTab = (t: Tab) => { const n = new URLSearchParams(params); n.set("tab", t); n.delete("snapshot"); setParams(n, { replace: true }); };

  return (
    <>
      <PageHead
        title={s.name}
        lede={<><Link to={`/manufacturers/${s.manufacturer_id}`}>{s.manufacturer_name}</Link> · <a href={s.url} target="_blank" rel="noopener noreferrer">{s.url} <ExternalLink size={12} /></a></>}
        actions={
          <>
            <button className="btn" onClick={() => runTest.mutate()} disabled={runTest.isPending} title="Fetch and extract now without storing anything">
              <FlaskConical size={15} aria-hidden /> {runTest.isPending ? "Testing…" : "Test (dry run)"}
            </button>
            <button className="btn" onClick={() => toggle.mutate(!s.enabled)}><Power size={15} aria-hidden /> {s.enabled ? "Disable" : "Enable"}</button>
            <button className="btn primary" onClick={() => scan.mutate({ id: s.id })} disabled={s.running || !s.enabled}>
              <Play size={15} aria-hidden /> {s.running ? "Scanning…" : "Scan now"}
            </button>
          </>
        }
      />
      {s.last_error && s.health !== "healthy" && (
        <div style={{ marginBottom: 16 }}>
          <Callout tone={s.health === "blocked" ? "warning" : "critical"}>
            <strong>Last scan failed</strong> ({s.consecutive_failures} consecutive): {s.last_error}. Previous data has been kept.
            {s.next_scan_at && <> Next automatic attempt {fmtRelative(s.next_scan_at)}.</>}
          </Callout>
        </div>
      )}
      {test && (
        <div style={{ marginBottom: 16 }}>
          <Card title="Dry-run result" sub="Nothing was stored" right={<button className="btn ghost sm" onClick={() => setTest(null)}>Close</button>}>
            {test.ok ? (
              <Callout tone="good">Extraction works: {test.items_found} item(s) found.</Callout>
            ) : (
              <Callout tone="critical">{test.error ?? test.warning ?? "Extraction failed"}</Callout>
            )}
            {test.sample && test.sample.length > 0 && (
              <ul className="small" style={{ margin: "12px 0" }}>
                {test.sample.map((x, i) => <li key={i}>{x.title}{x.model_year ? ` (${x.model_year})` : ""}</li>)}
              </ul>
            )}
            <pre className="pre" style={{ marginTop: 12 }}>{test.log.join("\n")}</pre>
          </Card>
        </div>
      )}
      <Tabs<Tab> value={tab} onChange={setTab} tabs={[
        ["overview", "Provenance"], ["scans", "Scan history"], ["versions", `Versions (${s.snapshot_count ?? 0})`],
        ["items", `Items (${s.item_counts?.active ?? 0})`],
      ]} />
      {tab === "overview" && (
        <div className="grid grid-2">
          <Card title="Provenance">
            <dl className="kv">
              <dt>Manufacturer</dt><dd>{s.manufacturer_name}</dd>
              <dt>URL</dt><dd><a href={s.url} target="_blank" rel="noopener noreferrer">{s.url}</a></dd>
              <dt>Market</dt><dd>{s.market === "GB" ? "United Kingdom (official UK source)" : s.market}</dd>
              <dt>Source type</dt><dd>{SOURCE_TYPE_LABELS[s.source_type] ?? s.source_type}</dd>
              <dt>Extraction method</dt><dd>{s.extraction_method}</dd>
              <dt>Adapter</dt><dd className="mono">{s.adapter}</dd>
              <dt>Verification</dt>
              <dd>
                {s.verified ? <>Verified {fmtDate(s.verified_at)}</> : <>Not verified <button className="btn sm" style={{ marginLeft: 8 }} onClick={() => verify.mutate()}>Mark verified</button></>}
                {s.verification_note && <div className="cell-sub">{s.verification_note}</div>}
              </dd>
            </dl>
          </Card>
          <Card title="Status & schedule">
            <dl className="kv">
              <dt>Health</dt><dd><HealthStatus health={s.enabled ? s.health : "disabled"} running={s.running} /></dd>
              <dt>Last scan</dt><dd>{fmtDateTime(s.last_scan_at)}</dd>
              <dt>Last successful scan</dt><dd>{fmtDateTime(s.last_success_at)}</dd>
              <dt>Last change detected</dt><dd>{fmtDateTime(s.last_change_at)}</dd>
              <dt>Baseline</dt><dd>{s.baseline_established ? "Established" : "Not yet — the first successful scan stores it"}</dd>
              <dt>Schedule</dt><dd>Every {s.schedule_hours === 168 ? "week" : s.schedule_hours === 24 ? "day" : `${s.schedule_hours} hours`}{s.next_scan_at ? ` · next ${fmtDateTime(s.next_scan_at)}` : ""}</dd>
              <dt>Open findings</dt><dd><Link to={`/intelligence?group=all&status=new`}>{s.open_findings ?? 0}</Link></dd>
              <dt>Configuration</dt><dd><pre className="pre">{JSON.stringify(s.config, null, 2)}</pre></dd>
            </dl>
          </Card>
        </div>
      )}
      {tab === "scans" && <ScanHistory sourceId={s.id} />}
      {tab === "versions" && <Versions sourceId={s.id} initial={params.get("snapshot")} />}
      {tab === "items" && <Items sourceId={s.id} />}
    </>
  );
}

function ScanHistory({ sourceId }: { sourceId: number }) {
  const [open, setOpen] = useState<number | null>(null);
  const { data, error, isLoading } = useQuery({
    queryKey: ["scans", sourceId], queryFn: () => api.get<Paged<Scan>>(`/scans${qs({ source_id: sourceId, limit: 100 })}`), refetchInterval: 10000,
  });
  const { data: detail } = useQuery({ queryKey: ["scan", open], queryFn: () => api.get<Scan>(`/scans/${open}`), enabled: open !== null });
  if (error) return <ErrorBox error={error} />;
  if (isLoading) return <Loading />;
  if (!data!.items.length) return <Card><Empty title="No scans yet">Use “Scan now” to run the first scan.</Empty></Card>;
  return (
    <Card flush>
      <div className="table-wrap">
        <table className="data">
          <thead><tr><th /><th>Started</th><th>Trigger</th><th>Result</th><th className="num">Items</th><th className="num">Changes</th><th className="num">Findings</th><th className="num">Downloaded</th><th className="num">Duration</th></tr></thead>
          <tbody>
            {data!.items.map((sc) => (
              <Fragment key={sc.id}>
                <tr className="clickable" onClick={() => setOpen(open === sc.id ? null : sc.id)}>
                  <td style={{ width: 28 }}>{open === sc.id ? <ChevronDown size={14} /> : <ChevronRight size={14} />}</td>
                  <td className="small">{fmtDateTime(sc.started_at)}</td>
                  <td className="small">{sc.trigger}</td>
                  <td><ScanStatus status={sc.status} />{sc.error_message && <div className="cell-sub truncate" title={sc.error_message}>{sc.error_message}</div>}</td>
                  <td className="num">{fmtNum(sc.items_found)}</td>
                  <td className="num">{sc.changes_detected}</td>
                  <td className="num">{sc.findings_created}</td>
                  <td className="num small">{fmtBytes(sc.bytes_downloaded)}</td>
                  <td className="num small">{fmtDuration(sc.duration_ms)}</td>
                </tr>
                {open === sc.id && (
                  <tr><td colSpan={9} style={{ background: "var(--surface-2)" }}>
                    <div className="small muted" style={{ marginBottom: 6 }}>Scan log · {sc.requests_made} request(s){sc.http_status ? ` · last HTTP ${sc.http_status}` : ""}</div>
                    <pre className="pre">{(detail?.id === sc.id ? detail.log : null)?.join("\n") || "Loading…"}</pre>
                  </td></tr>
                )}
              </Fragment>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

interface DiffResult {
  against: Snapshot | null; snapshot: Snapshot; text_diff: string; text_changed_chars?: number;
  items: { added: { key: string; title: string; url: string | null }[]; removed: { key: string; title: string }[];
    modified: { key: string; title: string; changes: { field: string; old: unknown; new: unknown; added: string[]; removed: string[]; changed: Record<string, [unknown, unknown]> }[] }[] };
}

function Versions({ sourceId, initial }: { sourceId: number; initial: string | null }) {
  const { data, error, isLoading } = useQuery({ queryKey: ["snapshots", sourceId], queryFn: () => api.get<Snapshot[]>(`/sources/${sourceId}/snapshots`) });
  const [sel, setSel] = useState<string | null>(initial);
  useEffect(() => { if (!sel && data?.length) setSel(String(data[0].id)); }, [data, sel]);
  const { data: diff, isLoading: diffLoading } = useQuery({
    queryKey: ["diff", sel], queryFn: () => api.get<DiffResult>(`/snapshots/${sel}/diff`), enabled: !!sel,
  });
  if (error) return <ErrorBox error={error} />;
  if (isLoading) return <Loading />;
  if (!data!.length) return <Card><Empty title="No stored versions yet">A version is stored on the first successful scan and whenever meaningful content changes.</Empty></Card>;
  return (
    <div className="grid grid-main-side" style={{ gridTemplateColumns: "280px minmax(0,1fr)" }}>
      <Card title="Versions" flush>
        <table className="data">
          <tbody>
            {data!.map((sn) => (
              <tr key={sn.id} className={`clickable ${String(sn.id) === sel ? "selected" : ""}`} onClick={() => setSel(String(sn.id))}>
                <td><div className="cell-title">Version {sn.version}</div><div className="cell-sub">{fmtDateTime(sn.created_at)} · {fmtNum(sn.item_count)} items</div></td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
      <Card title={diff ? `Version ${diff.snapshot.version}${diff.against ? ` compared with version ${diff.against.version}` : " (first version)"}` : "Comparison"}>
        {diffLoading || !diff ? <Loading /> : (
          <div className="stack">
            <div className="row small">
              <span className="muted">Raw evidence:</span>
              {diff.snapshot.documents.map((d) => (
                <a key={d.id} className="btn sm" href={`/api/snapshots/${diff.snapshot.id}/documents/${d.id}/raw`} title={d.url}>
                  <Download size={13} aria-hidden /> {hostOf(d.url)} ({fmtBytes(d.raw_size)})
                </a>
              ))}
            </div>
            {!diff.against ? (
              <Callout tone="plain">This is the baseline version. Later versions are compared against the one before them.</Callout>
            ) : (
              <>
                <div className="row">
                  <span className="badge">{diff.items.added.length} added</span>
                  <span className="badge">{diff.items.removed.length} removed</span>
                  <span className="badge">{diff.items.modified.length} modified</span>
                </div>
                {diff.items.added.length > 0 && <div><h3 style={{ marginBottom: 6 }}>Added</h3><ul className="small">{diff.items.added.map((i) => <li key={i.key}>{i.url ? <a href={i.url} target="_blank" rel="noopener noreferrer">{i.title}</a> : i.title}</li>)}</ul></div>}
                {diff.items.removed.length > 0 && <div><h3 style={{ marginBottom: 6 }}>Removed</h3><ul className="small">{diff.items.removed.map((i) => <li key={i.key}>{i.title}</li>)}</ul></div>}
                {diff.items.modified.length > 0 && (
                  <div>
                    <h3 style={{ marginBottom: 6 }}>Modified</h3>
                    <table className="data">
                      <thead><tr><th>Item</th><th>Field</th><th>Previous</th><th>Current</th></tr></thead>
                      <tbody>
                        {diff.items.modified.flatMap((m) => m.changes.flatMap((c) => {
                          if (Object.keys(c.changed).length) {
                            return Object.entries(c.changed).map(([k, [o, n]]) => (
                              <tr key={`${m.key}-${c.field}-${k}`}><td className="small">{m.title}</td><td className="small">{k}</td><td className="small">{String(o ?? "—")}</td><td className="small">{String(n ?? "—")}</td></tr>));
                          }
                          const prev = c.added.length || c.removed.length ? c.removed.map((x) => `−${x}`).join(", ") || "—" : String(c.old ?? "—");
                          const next = c.added.length || c.removed.length ? c.added.map((x) => `+${x}`).join(", ") || "—" : String(c.new ?? "—");
                          return [<tr key={`${m.key}-${c.field}`}><td className="small">{m.title}</td><td className="small">{c.field}</td><td className="small">{prev}</td><td className="small">{next}</td></tr>];
                        }))}
                      </tbody>
                    </table>
                  </div>
                )}
                <div>
                  <h3 style={{ marginBottom: 6 }}>Normalised text difference</h3>
                  {diff.text_diff ? <DiffBlock text={diff.text_diff} /> : <div className="muted small">No text difference.</div>}
                </div>
              </>
            )}
          </div>
        )}
      </Card>
    </div>
  );
}

function Items({ sourceId }: { sourceId: number }) {
  const [status, setStatus] = useState("active");
  const [q, setQ] = useState("");
  const { data, error, isLoading } = useQuery({
    queryKey: ["items", sourceId, status, q], queryFn: () => api.get<SourceItem[]>(`/sources/${sourceId}/items${qs({ status, q })}`),
  });
  return (
    <>
      <div className="filters">
        <input type="search" placeholder="Filter by title…" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Filter items" />
        <select value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Item status">
          <option value="active">Currently listed</option><option value="missing">Missing (not yet confirmed)</option><option value="removed">Removed</option><option value="">All</option>
        </select>
        <span className="muted small">{data?.length ?? 0} item(s)</span>
      </div>
      {error ? <ErrorBox error={error} /> : isLoading ? <Loading /> : !data!.length ? <Card><Empty title="No items" /></Card> : (
        <Card flush>
          <div className="table-wrap">
            <table className="data">
              <thead><tr><th>Item</th><th>Type</th><th>Model year</th><th>Key data</th><th>First seen</th><th>Status</th></tr></thead>
              <tbody>
                {data!.map((it) => (
                  <tr key={it.id}>
                    <td style={{ maxWidth: 380 }}>
                      <div className="cell-title">{it.url ? <a href={it.url} target="_blank" rel="noopener noreferrer">{String(it.data._page_title ?? it.title)}</a> : it.title}</div>
                      {it.published_at && <div className="cell-sub">Published {fmtDate(it.published_at)}</div>}
                    </td>
                    <td className="small">{it.item_type}</td>
                    <td className="small">{it.model_year ?? "—"}</td>
                    <td className="small" style={{ maxWidth: 320 }}><ItemData data={it.data} /></td>
                    <td className="small muted">{fmtDate(it.first_seen_at)}</td>
                    <td className="small">{it.status}{it.missing_count ? ` (${it.missing_count})` : ""}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}
    </>
  );
}

function ItemData({ data }: { data: Record<string, unknown> }) {
  const parts: string[] = [];
  if (data.price_text) parts.push(String(data.price_text));
  if (Array.isArray(data.tags) && data.tags.length) parts.push((data.tags as string[]).join(", "));
  if (Array.isArray(data.colours) && data.colours.length) parts.push(`${(data.colours as string[]).length} colours`);
  if (data.specs && typeof data.specs === "object") parts.push(`${Object.keys(data.specs as object).length} spec fields`);
  if (data.lastmod) parts.push(`lastmod ${fmtDate(String(data.lastmod))}`);
  return <span className="ink-2">{parts.join(" · ") || "—"}</span>;
}

export function AddSourceForm({ manufacturerId, onDone }: { manufacturerId?: number; onDone: () => void }) {
  const qc = useQueryClient();
  const toast = useToast();
  const { data: manufacturers } = useQuery({ queryKey: ["manufacturers"], queryFn: () => api.get<Manufacturer[]>("/manufacturers") });
  const { data: adapters } = useQuery({ queryKey: ["adapters"], queryFn: () => api.get<AdapterInfo[]>("/adapters") });
  const [form, setForm] = useState({
    manufacturer_id: manufacturerId ? String(manufacturerId) : "", name: "", url: "", market: "GB", source_type: "page",
    adapter: "page_text", schedule_hours: "24", config: "{}", verification_note: "",
  });
  const adapter = adapters?.find((a) => a.key === form.adapter);
  const m = manufacturers?.find((x) => String(x.id) === form.manufacturer_id);
  const create = useMutation({
    mutationFn: () => {
      let config: unknown;
      try { config = JSON.parse(form.config || "{}"); } catch { throw new Error("Configuration must be valid JSON"); }
      return api.post<Source>("/sources", {
        manufacturer_id: Number(form.manufacturer_id), name: form.name, url: form.url, market: form.market,
        source_type: form.source_type, adapter: form.adapter, schedule_hours: Number(form.schedule_hours), config,
        verification_note: form.verification_note || null,
      });
    },
    onSuccess: (s) => { toast(`Source “${s.name}” added (unverified). Use “Test (dry run)” to verify it.`); qc.invalidateQueries(); onDone(); },
    onError: (e) => toast(errMsg(e), true),
  });
  const up = (k: keyof typeof form) => (e: { target: { value: string } }) => setForm((f) => ({ ...f, [k]: e.target.value }));
  return (
    <Card title="Add a source" sub="Only add official URLs you have checked. New sources are marked unverified until you confirm them.">
      <form className="stack" onSubmit={(e) => { e.preventDefault(); create.mutate(); }}>
        <div className="form-grid">
          <label className="field">Manufacturer
            <select value={form.manufacturer_id} onChange={up("manufacturer_id")} required disabled={!!manufacturerId}>
              <option value="">Choose…</option>
              {manufacturers?.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}
            </select>
            {m && <span className="hint">Allowed domains: {m.allowed_domains.length ? m.allowed_domains.join(", ") : "none — set them on the manufacturer first"}</span>}
          </label>
          <label className="field">Name<input type="text" value={form.name} onChange={up("name")} required maxLength={200} placeholder="e.g. Kawasaki UK — model range" /></label>
          <label className="field" style={{ gridColumn: "1 / -1" }}>URL<input type="url" value={form.url} onChange={up("url")} required placeholder="https://…" /></label>
          <label className="field">Market
            <select value={form.market} onChange={up("market")}><option value="GB">GB (UK)</option><option value="EU">EU</option><option value="INTL">International</option></select>
          </label>
          <label className="field">Source type
            <select value={form.source_type} onChange={up("source_type")}>{Object.entries(SOURCE_TYPE_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
          </label>
          <label className="field">Adapter
            <select value={form.adapter} onChange={up("adapter")}>{adapters?.map((a) => <option key={a.key} value={a.key}>{a.label}</option>)}</select>
            {adapter && <span className="hint">{adapter.description}</span>}
          </label>
          <label className="field">Schedule
            <select value={form.schedule_hours} onChange={up("schedule_hours")}><option value="24">Daily</option><option value="168">Weekly</option><option value="12">Every 12 hours</option></select>
          </label>
        </div>
        <label className="field">Adapter configuration (JSON)
          <textarea rows={4} className="mono" value={form.config} onChange={up("config")} />
          {adapter && Object.keys(adapter.config_help).length > 0 && (
            <span className="hint">{Object.entries(adapter.config_help).map(([k, v]) => <span key={k}><code>{k}</code>: {v}<br /></span>)}</span>
          )}
        </label>
        <label className="field">How was this URL verified? <input type="text" value={form.verification_note} onChange={up("verification_note")} placeholder="e.g. Linked from the official UK homepage footer" /></label>
        <div className="row"><button className="btn primary" type="submit" disabled={create.isPending}>Add source</button><button className="btn" type="button" onClick={onDone}>Cancel</button></div>
      </form>
    </Card>
  );
}
