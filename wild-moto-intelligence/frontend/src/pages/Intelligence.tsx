import { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCheck, Download, ExternalLink, GitCompareArrows } from "lucide-react";
import { api, qs, type Finding, type Manufacturer, type Paged } from "../api";
import {
  Callout, Card, Confidence, Drawer, Empty, ErrorBox, Loading, PageHead, ReviewStatus, Tabs, errMsg, useToast,
} from "../components";
import { UK_LABELS, fmtDate, fmtDateTime, fmtRelative } from "../format";

type Group = "model_intelligence" | "news" | "all";
const PAGE = 50;

interface Meta { categories: { key: string; label: string; count: number }[] }

export default function Intelligence() {
  const [params, setParams] = useSearchParams();
  const group = (params.get("group") as Group) || "model_intelligence";
  const status = params.get("status") ?? "new";
  const category = params.get("category") ?? "";
  const manufacturer = params.get("manufacturer") ?? "";
  const confidence = params.get("confidence") ?? "";
  const q = params.get("q") ?? "";
  const page = Number(params.get("page") ?? 0);
  const selectedId = params.get("finding");
  const [search, setSearch] = useState(q);
  const qc = useQueryClient();
  const toast = useToast();

  useEffect(() => setSearch(q), [q]);
  const set = (patch: Record<string, string | null>) => {
    const next = new URLSearchParams(params);
    for (const [k, v] of Object.entries(patch)) { if (v === null || v === "") next.delete(k); else next.set(k, v); }
    if (!("page" in patch)) next.delete("page");
    setParams(next, { replace: true });
  };

  const filterParams = {
    group: category ? undefined : group === "all" ? undefined : group,
    status: status === "any" ? undefined : status,
    category: category ? [category] : undefined,
    manufacturer_id: manufacturer || undefined,
    confidence: confidence || undefined,
    q: q || undefined,
  };
  const { data, error, isLoading } = useQuery({
    queryKey: ["findings", filterParams, page],
    queryFn: () => api.get<Paged<Finding>>(`/findings${qs({ ...filterParams, limit: PAGE, offset: page * PAGE })}`),
    placeholderData: keepPreviousData,
  });
  const { data: meta } = useQuery({ queryKey: ["findings-meta"], queryFn: () => api.get<Meta>("/findings/meta") });
  const { data: manufacturers } = useQuery({ queryKey: ["manufacturers"], queryFn: () => api.get<Manufacturer[]>("/manufacturers") });
  const { data: selected } = useQuery({
    queryKey: ["finding", selectedId], queryFn: () => api.get<Finding>(`/findings/${selectedId}`), enabled: !!selectedId,
  });

  const review = useMutation({
    mutationFn: ({ id, review_status, review_note }: { id: number; review_status: string; review_note?: string }) =>
      api.patch<Finding>(`/findings/${id}`, { review_status, review_note }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["findings"] }); qc.invalidateQueries({ queryKey: ["finding"] }); qc.invalidateQueries({ queryKey: ["overview"] }); },
    onError: (e) => toast(errMsg(e), true),
  });
  const bulk = useMutation({
    mutationFn: (ids: number[]) => api.post<{ updated: number }>("/findings/bulk-review", { ids, review_status: "reviewed" }),
    onSuccess: (r) => { toast(`Marked ${r.updated} finding(s) as reviewed`); qc.invalidateQueries(); },
    onError: (e) => toast(errMsg(e), true),
  });

  const exportHref = (format: string) => `/api/reports/findings${qs({ ...filterParams, format })}`;
  const monitored = useMemo(() => (manufacturers ?? []).filter((m) => (m.source_count ?? 0) > 0), [manufacturers]);
  const total = data?.total ?? 0;

  return (
    <>
      <PageHead
        title="New Model Intelligence"
        lede="Categorised changes detected on official manufacturer sources, with the evidence behind each confidence label. A missing model is a prompt to check, not automatically an error."
        actions={
          <>
            <a className="btn" href={exportHref("html")}><Download size={15} aria-hidden /> Report (HTML)</a>
            <a className="btn" href={exportHref("csv")}>CSV</a>
            <a className="btn" href={exportHref("json")}>JSON</a>
          </>
        }
      />
      <Tabs<Group>
        value={category ? "all" : group}
        onChange={(g) => set({ group: g, category: null })}
        tabs={[["model_intelligence", "Models, years & specs"], ["news", "News & press releases"], ["all", "All findings"]]}
      />
      <div className="filters">
        <form onSubmit={(e) => { e.preventDefault(); set({ q: search }); }}>
          <input type="search" placeholder="Search title or model…" value={search} onChange={(e) => setSearch(e.target.value)} aria-label="Search findings" />
        </form>
        <select value={status} onChange={(e) => set({ status: e.target.value })} aria-label="Review status">
          <option value="new">Needs review</option>
          <option value="reviewed,actioned">Reviewed / actioned</option>
          <option value="dismissed">Dismissed</option>
          <option value="any">Any status</option>
        </select>
        <select value={manufacturer} onChange={(e) => set({ manufacturer: e.target.value })} aria-label="Manufacturer">
          <option value="">All manufacturers</option>
          {monitored.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
        </select>
        <select value={category} onChange={(e) => set({ category: e.target.value })} aria-label="Category">
          <option value="">All categories</option>
          {(meta?.categories ?? []).filter((c) => c.count > 0 || c.key === category).map((c) => <option key={c.key} value={c.key}>{c.label} ({c.count})</option>)}
        </select>
        <select value={confidence} onChange={(e) => set({ confidence: e.target.value })} aria-label="Confidence">
          <option value="">Any confidence</option>
          <option value="high">High</option>
          <option value="medium">Medium</option>
          <option value="low">Low</option>
          <option value="high,medium">High or medium</option>
        </select>
        <span className="muted small" style={{ marginLeft: "auto" }}>{total} finding{total === 1 ? "" : "s"}</span>
        {status === "new" && (data?.items.length ?? 0) > 0 && (
          <button className="btn sm" onClick={() => { if (confirm(`Mark the ${data!.items.length} findings on this page as reviewed?`)) bulk.mutate(data!.items.map((f) => f.id)); }}>
            <CheckCheck size={14} aria-hidden /> Mark page reviewed
          </button>
        )}
      </div>

      {error ? <ErrorBox error={error} /> : isLoading ? <Loading /> : (
        <Card flush>
          {data!.items.length === 0 ? (
            <Empty title="No findings match these filters">
              {status === "new" ? "Nothing is waiting for review. New findings appear here after scans detect changes." : "Try widening the filters."}
            </Empty>
          ) : (
            <div className="table-wrap">
              <table className="data">
                <thead><tr><th>Finding</th><th>Category</th><th>Change</th><th>Confidence</th><th>UK relevance</th><th>Detected</th><th>Status</th></tr></thead>
                <tbody>
                  {data!.items.map((f) => (
                    <tr key={f.id} className={`clickable ${String(f.id) === selectedId ? "selected" : ""}`} onClick={() => set({ finding: String(f.id), page: String(page) })}>
                      <td style={{ maxWidth: 380 }}>
                        <div className="cell-title">{f.title}</div>
                        <div className="cell-sub">{f.manufacturer_name} · {f.source_name}{f.published_at ? ` · published ${fmtDate(f.published_at)}` : ""}</div>
                      </td>
                      <td><span className="badge">{f.category_label}</span>{f.model_year ? <div className="cell-sub">MY {f.model_year}</div> : null}</td>
                      <td className="small" style={{ maxWidth: 260 }}><ChangeSummary f={f} /></td>
                      <td><Confidence level={f.confidence} /></td>
                      <td className="small ink-2">{f.uk_relevance === "uk_official" ? "Official UK" : "Unconfirmed"}</td>
                      <td className="muted small" title={fmtDateTime(f.detected_at)}>{fmtRelative(f.detected_at)}</td>
                      <td><ReviewStatus status={f.review_status} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {total > PAGE && (
            <div className="row" style={{ padding: 12, borderTop: "1px solid var(--border)", justifyContent: "flex-end" }}>
              <button className="btn sm" disabled={page === 0} onClick={() => set({ page: String(page - 1) })}>Previous</button>
              <span className="muted small">Page {page + 1} of {Math.ceil(total / PAGE)}</span>
              <button className="btn sm" disabled={(page + 1) * PAGE >= total} onClick={() => set({ page: String(page + 1) })}>Next</button>
            </div>
          )}
        </Card>
      )}

      <FindingDrawer finding={selectedId ? selected : undefined} onClose={() => set({ finding: null, page: String(page) })}
                     onReview={(review_status, review_note) => selected && review.mutate({ id: selected.id, review_status, review_note })}
                     busy={review.isPending} />
    </>
  );
}

function ChangeSummary({ f }: { f: Finding }) {
  if (f.category === "press_release") return <span className="muted">New announcement</span>;
  const prev = f.previous_value?.split("\n")[0];
  const next = f.new_value?.split("\n")[0];
  if (!prev && !next) return <span className="muted">—</span>;
  return (
    <span className="truncate" style={{ display: "block", maxWidth: 260 }} title={`${f.previous_value ?? "—"} → ${f.new_value ?? "—"}`}>
      {prev ? <span className="muted">{prev} → </span> : null}{next ?? <span className="muted">removed</span>}
    </span>
  );
}

function FindingDrawer({ finding: f, onClose, onReview, busy }: {
  finding?: Finding; onClose: () => void; onReview: (status: string, note?: string) => void; busy: boolean;
}) {
  const [note, setNote] = useState("");
  useEffect(() => setNote(f?.review_note ?? ""), [f?.id, f?.review_note]);
  if (!f) return <Drawer open={false} onClose={onClose} title="">{null}</Drawer>;
  return (
    <Drawer
      open
      onClose={onClose}
      title={f.title}
      sub={<>{f.category_label} · detected {fmtDateTime(f.detected_at)}{f.published_at ? ` · published ${fmtDate(f.published_at)}` : ""}</>}
      footer={
        <>
          <input type="text" placeholder="Review note (optional)" value={note} onChange={(e) => setNote(e.target.value)} style={{ flex: 1, minWidth: 180 }} aria-label="Review note" />
          <button className="btn primary sm" disabled={busy} onClick={() => onReview("reviewed", note)}>Reviewed</button>
          <button className="btn sm" disabled={busy} onClick={() => onReview("actioned", note)}>Actioned</button>
          <button className="btn sm" disabled={busy} onClick={() => onReview("dismissed", note)}>Dismiss</button>
          {f.review_status !== "new" && <button className="btn ghost sm" disabled={busy} onClick={() => onReview("new", note)}>Reopen</button>}
        </>
      }
    >
      <div className="stack">
        <div className="row">
          <ReviewStatus status={f.review_status} />
          <Confidence level={f.confidence} />
          <span className="badge outline">{UK_LABELS[f.uk_relevance] ?? f.uk_relevance}</span>
        </div>
        {f.uk_relevance !== "uk_official" && (
          <Callout tone="warning">This came from a non-UK source. Do not assume UK availability until a UK source confirms it.</Callout>
        )}
        {f.category === "discontinued" && (
          <Callout tone="plain">A model disappearing from a listing can be caused by stock, market availability or site edits. Check with the manufacturer before treating it as discontinued.</Callout>
        )}
        <dl className="kv">
          <dt>Manufacturer</dt><dd>{f.manufacturer_name}</dd>
          {f.model_name && <><dt>Model</dt><dd>{f.model_id ? <Link to={`/specs/${f.model_id}`}>{f.model_name}</Link> : f.model_name}</dd></>}
          {f.model_year && <><dt>Model year</dt><dd>{f.model_year}</dd></>}
          {f.field && <><dt>Field</dt><dd>{f.field}</dd></>}
          <dt>Source</dt><dd><Link to={`/sources/${f.source_id}`}>{f.source_name}</Link></dd>
          <dt>Source URL</dt><dd><a href={f.source_url} target="_blank" rel="noopener noreferrer">{f.source_url} <ExternalLink size={12} /></a></dd>
          {f.item_url && f.item_url !== f.source_url && <><dt>Item URL</dt><dd><a href={f.item_url} target="_blank" rel="noopener noreferrer">{f.item_url} <ExternalLink size={12} /></a></dd></>}
          {f.reviewed_at && <><dt>Reviewed</dt><dd>{fmtDateTime(f.reviewed_at)}{f.review_note ? ` — ${f.review_note}` : ""}</dd></>}
        </dl>

        {(f.previous_value || f.new_value) && f.category !== "press_release" && (
          <div>
            <h3 style={{ marginBottom: 8 }}>Change</h3>
            {f.category === "content_update" && f.field === "text" && !f.previous_value ? (
              <DiffBlock text={f.new_value ?? ""} />
            ) : (
              <div className="change-grid">
                <div><div className="muted small" style={{ marginBottom: 4 }}>Previous</div><pre className="pre">{f.previous_value ?? "—"}</pre></div>
                <div><div className="muted small" style={{ marginBottom: 4 }}>Current</div><pre className="pre">{f.new_value ?? "—"}</pre></div>
              </div>
            )}
          </div>
        )}

        <div>
          <h3 style={{ marginBottom: 8 }}>Evidence</h3>
          <ul className="evidence">
            {f.evidence.map((e, i) => <li key={i}><span className="rule">{e.rule}</span><span>{e.detail}</span></li>)}
          </ul>
        </div>

        {f.snapshot_id && (
          <div className="row">
            <Link className="btn sm" to={`/sources/${f.source_id}?tab=versions&snapshot=${f.snapshot_id}`}>
              <GitCompareArrows size={14} aria-hidden /> Compare source versions
            </Link>
          </div>
        )}
      </div>
    </Drawer>
  );
}

export function DiffBlock({ text }: { text: string }) {
  return (
    <pre className="pre diff">
      {text.split("\n").map((line, i) => {
        const cls = line.startsWith("+++") || line.startsWith("---") ? "hunk" : line.startsWith("+") ? "add" : line.startsWith("-") ? "del" : line.startsWith("@@") ? "hunk" : "";
        return <span key={i} className={cls}>{line || " "}{"\n"}</span>;
      })}
    </pre>
  );
}
