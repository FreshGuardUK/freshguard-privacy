import { useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { Copy, Download, ExternalLink } from "lucide-react";
import { api, type ModelDetail, type ModelSummary } from "../api";
import { Callout, Card, Confidence, Empty, ErrorBox, Loading, PageHead, copyText, errMsg, useToast } from "../components";
import { fmtDate, fmtDateTime } from "../format";

export default function Specs() {
  const { id } = useParams();
  const navigate = useNavigate();
  const [q, setQ] = useState("");
  const [onlySpecs, setOnlySpecs] = useState(true);
  const { data: models, error, isLoading } = useQuery({
    queryKey: ["models-all", onlySpecs], queryFn: () => api.get<ModelSummary[]>(`/models${onlySpecs ? "?with_specs=true" : ""}`),
  });
  const filtered = useMemo(() => (models ?? []).filter((m) => !q || `${m.manufacturer_name} ${m.name} ${m.aliases.join(" ")}`.toLowerCase().includes(q.toLowerCase())), [models, q]);
  return (
    <>
      <PageHead title="Technical Specifications" lede="Specifications recorded from official sources with provenance. Values are never silently overwritten — changes are versioned and disagreements between sources are flagged." />
      <div className="grid" style={{ gridTemplateColumns: "300px minmax(0,1fr)", alignItems: "start" }}>
        <Card title="Models" flush>
          <div style={{ padding: 10, borderBottom: "1px solid var(--border)" }} className="stack">
            <input type="search" placeholder="Search models…" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search models" />
            <label className="check small"><input type="checkbox" checked={onlySpecs} onChange={(e) => setOnlySpecs(e.target.checked)} /> Only models with specifications</label>
          </div>
          {error ? <ErrorBox error={error} /> : isLoading ? <Loading /> : !filtered.length ? (
            <Empty title="No models">{onlySpecs ? "Specifications appear after spec-page sources have been scanned." : "Run scans to populate the catalogue."}</Empty>
          ) : (
            <div style={{ maxHeight: "70vh", overflowY: "auto" }}>
              <table className="data">
                <tbody>
                  {filtered.map((m) => (
                    <tr key={m.id} className={`clickable ${String(m.id) === id ? "selected" : ""}`} onClick={() => navigate(`/specs/${m.id}`)}>
                      <td><div className="cell-title">{m.name}</div><div className="cell-sub">{m.manufacturer_name}{m.latest_model_year ? ` · MY ${m.latest_model_year}` : ""}{m.spec_count ? ` · ${m.spec_count} specs` : ""}</div></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
        {id ? <ModelPanel id={id} /> : <Card><Empty title="Choose a model">Select a model to see its specifications, colours, model years and source provenance.</Empty></Card>}
      </div>
    </>
  );
}

interface DealerWebsData {
  model: string; manufacturer: string; model_year: number | null; sources: string[];
  fields: { label: string; value: string; source_fields: string[] }[];
  not_confirmed: string[]; not_included: string[]; text: string; html: string; colours: string[];
  image_names: { zip: string; per_colour: Record<string, string> };
}

function CopyButton({ text, label = "Copy", what }: { text: string; label?: string; what?: string }) {
  const toast = useToast();
  return (
    <button className="btn sm" title={what ? `Copy ${what}` : "Copy"}
            onClick={() => copyText(text).then(() => toast(what ? `Copied ${what}` : "Copied"), (e) => toast(errMsg(e), true))}>
      <Copy size={13} aria-hidden /> {label}
    </button>
  );
}

function DealerWebsPanel({ modelId, sourceId }: { modelId: string; sourceId: number }) {
  const { data, error, isLoading } = useQuery({
    queryKey: ["dealerwebs", modelId, sourceId],
    queryFn: () => api.get<DealerWebsData>(`/models/${modelId}/dealerwebs?source_id=${sourceId}`),
  });
  if (error) return <ErrorBox error={error} />;
  if (isLoading || !data) return <Loading label="Preparing DealerWebs fields…" />;
  const base = `/api/models/${modelId}/export?profile=dealerwebs&source_id=${sourceId}&download=true`;
  return (
    <Card title="DealerWebs CMS specification"
          sub={`House format: bold label, line break, value. ${data.fields.length} fields from the official source, copied exactly as published.`}
          right={
            <>
              <CopyButton text={data.text} label="Copy all" what="all fields (text)" />
              <CopyButton text={data.html} label="Copy HTML" what="all fields (CMS HTML)" />
              <a className="btn sm" href={`${base}&format=text`}><Download size={13} aria-hidden /> .txt</a>
            </>
          } flush>
      <div className="table-wrap">
        <table className="data">
          <thead><tr><th style={{ width: 190 }}>DealerWebs field</th><th>Value</th><th style={{ width: 90 }} /></tr></thead>
          <tbody>
            {data.fields.map((f) => (
              <tr key={f.label}>
                <td className="small cell-title">{f.label}</td>
                <td className="small" title={`From the manufacturer's "${f.source_fields.join('" + "')}"`}>{f.value}</td>
                <td style={{ textAlign: "right" }}><CopyButton text={f.value} what={f.label} /></td>
              </tr>
            ))}
            {data.not_confirmed.map((label) => (
              <tr key={label}>
                <td className="small muted">{label}</td>
                <td className="small muted" colSpan={2}>Not confirmed by the official source — leave blank</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {data.colours.length > 0 && (
        <div style={{ padding: "12px 16px", borderTop: "1px solid var(--border)" }}>
          <div className="small cell-title" style={{ marginBottom: 6 }}>Image file names</div>
          <div className="stack" style={{ gap: 6 }}>
            {Object.entries(data.image_names.per_colour).map(([colour, name]) => (
              <div key={colour} className="row small"><span className="mono">{name}</span><span className="muted">({colour})</span><CopyButton text={name} what="file name" /></div>
            ))}
            <div className="row small"><span className="mono">{data.image_names.zip}</span><span className="muted">(zip)</span><CopyButton text={data.image_names.zip} what="zip name" /></div>
          </div>
        </div>
      )}
      {data.not_included.length > 0 && (
        <div className="small muted" style={{ padding: "10px 16px", borderTop: "1px solid var(--border)" }}>
          Also published by the manufacturer but not a DealerWebs field: {data.not_included.join(", ")}.
        </div>
      )}
    </Card>
  );
}

function ModelPanel({ id }: { id: string }) {
  const toast = useToast();
  const { data: m, error, isLoading } = useQuery({ queryKey: ["model", id], queryFn: () => api.get<ModelDetail>(`/models/${id}`) });
  const sources = useMemo(() => Array.from(new Map((m?.specs ?? []).map((s) => [s.source_id, s.source_name])).entries()), [m]);
  const [sourceId, setSourceId] = useState<number | null>(null);
  const [format, setFormat] = useState<"html" | "json">("html");
  const activeSource = sourceId ?? sources[0]?.[0] ?? null;
  const { data: exported, error: exportError } = useQuery({
    queryKey: ["export", id, activeSource, format],
    queryFn: () => api.text(`/models/${id}/export?format=${format}${activeSource ? `&source_id=${activeSource}` : ""}`),
    enabled: !!m && m.specs.length > 0,
  });
  if (error) return <ErrorBox error={error} />;
  if (isLoading || !m) return <Loading />;
  const groups = new Map<string, typeof m.specs>();
  for (const s of m.specs.filter((x) => x.source_id === activeSource)) {
    const g = s.group ?? "General";
    groups.set(g, [...(groups.get(g) ?? []), s]);
  }
  const conflicts = m.findings.filter((f) => f.category === "spec_conflict" && f.review_status === "new");
  return (
    <div className="stack">
      <Card title={m.name} sub={`${m.manufacturer_name}${m.category ? ` · ${m.category}` : ""}${m.aliases.length ? ` · also listed as ${m.aliases.join(", ")}` : ""}`}
            right={m.official_url && <a className="btn sm" href={m.official_url} target="_blank" rel="noopener noreferrer">Official page <ExternalLink size={12} /></a>}>
        <dl className="kv">
          <dt>Latest model year</dt><dd>{m.latest_model_year ?? "Not stated by sources"}</dd>
          <dt>UK price (official)</dt><dd>{m.uk_price_text ?? "Not published"}</dd>
          <dt>Status</dt><dd>{m.status === "active" ? "Listed" : "Possibly discontinued — check before acting"}</dd>
          <dt>Model years seen</dt><dd>{m.years.length ? m.years.map((y) => <span key={y.year} title={y.evidence ?? ""} className="badge outline" style={{ marginRight: 4 }}>{y.year}</span>) : "—"}</dd>
          <dt>Colours</dt><dd>{m.colours.filter((c) => c.active).map((c) => c.name).join(", ") || "—"}</dd>
          <dt>First / last seen</dt><dd>{fmtDate(m.first_seen_at)} / {fmtDate(m.last_seen_at)}</dd>
        </dl>
      </Card>
      {conflicts.length > 0 && <Callout tone="warning"><strong>{conflicts.length} specification conflict(s)</strong> between sources need review. Neither value has been overwritten. <Link to="/intelligence?category=spec_conflict">Review conflicts</Link></Callout>}
      {m.specs.length === 0 ? (
        <Card><Empty title="No specifications recorded">Add a specification-page source for this model to record its official specifications.</Empty></Card>
      ) : (
        <>
          <Card title="Specifications" sub={sources.length > 1 ? "Values shown for one source at a time" : `From ${sources[0]?.[1]}`}
                right={sources.length > 1 && (
                  <select value={activeSource ?? ""} onChange={(e) => setSourceId(Number(e.target.value))} aria-label="Source">
                    {sources.map(([sid, name]) => <option key={sid} value={sid}>{name}</option>)}
                  </select>
                )} flush>
            <div className="table-wrap">
              <table className="data">
                <thead><tr><th>Group</th><th>Specification</th><th>Value</th><th>Model year</th><th>Observed</th></tr></thead>
                <tbody>
                  {Array.from(groups.entries()).flatMap(([g, rows]) => rows.map((r, i) => (
                    <tr key={r.id}>
                      <td className="small muted">{i === 0 ? g : ""}</td>
                      <td className="small">{r.field}</td>
                      <td className="small cell-title">{r.value}</td>
                      <td className="small">{r.model_year ?? "—"}</td>
                      <td className="small muted" title={r.source_url}>{fmtDateTime(r.observed_at)}</td>
                    </tr>
                  )))}
                </tbody>
              </table>
            </div>
          </Card>
          {activeSource !== null && <DealerWebsPanel modelId={id} sourceId={activeSource} />}
          <Card title="Other formats" sub="Generic semantic HTML or JSON with the manufacturer's own labels and groups"
                right={
                  <>
                    <div className="btn-group">
                      <button className={`btn sm ${format === "html" ? "on" : ""}`} onClick={() => setFormat("html")}>HTML</button>
                      <button className={`btn sm ${format === "json" ? "on" : ""}`} onClick={() => setFormat("json")}>JSON</button>
                    </div>
                    <button className="btn sm" disabled={!exported} onClick={() => exported && copyText(exported).then(() => toast("Copied to clipboard"), (e) => toast(errMsg(e), true))}><Copy size={13} aria-hidden /> Copy</button>
                    <a className="btn sm" href={`/api/models/${id}/export?format=${format}&download=true${activeSource ? `&source_id=${activeSource}` : ""}`}><Download size={13} aria-hidden /> Download</a>
                  </>
                }>
            {exportError ? <ErrorBox error={exportError} /> : <pre className="pre">{exported ?? "Generating…"}</pre>}
            <div className="small muted" style={{ marginTop: 8 }}>Export is validated (escaped values, no inline styles or scripts, consistent headings) before it is shown.</div>
          </Card>
        </>
      )}
      {m.spec_history.length > 0 && (
        <Card title="Specification history" sub="Superseded values, kept for audit" flush>
          <div className="table-wrap">
            <table className="data">
              <thead><tr><th>Specification</th><th>Previous value</th><th>Source</th><th>Observed</th></tr></thead>
              <tbody>{m.spec_history.map((h, i) => <tr key={i}><td className="small">{h.group ? `${h.group} › ` : ""}{h.field}</td><td className="small">{h.value}</td><td className="small">{h.source_name}</td><td className="small muted">{fmtDateTime(h.observed_at)}</td></tr>)}</tbody>
            </table>
          </div>
        </Card>
      )}
      {m.findings.length > 0 && (
        <Card title="Findings for this model" flush>
          <table className="data"><tbody>{m.findings.slice(0, 15).map((f) => (
            <tr key={f.id}><td><Link to={`/intelligence?group=all&status=any&finding=${f.id}`}>{f.title}</Link><div className="cell-sub">{f.category_label} · {fmtDate(f.detected_at)}</div></td><td><Confidence level={f.confidence} /></td></tr>
          ))}</tbody></table>
        </Card>
      )}
    </div>
  );
}
