import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ExternalLink, Play, Plus } from "lucide-react";
import { api, type Manufacturer, type ModelSummary } from "../api";
import { Callout, Card, Empty, ErrorBox, HealthStatus, Loading, PageHead, Status, errMsg, useToast } from "../components";
import { SOURCE_TYPE_LABELS, fmtDateTime, fmtRelative } from "../format";
import { AddSourceForm, useScanSource } from "./Sources";

export default function Manufacturers() {
  const navigate = useNavigate();
  const [adding, setAdding] = useState(false);
  const { data, error, isLoading } = useQuery({ queryKey: ["manufacturers"], queryFn: () => api.get<Manufacturer[]>("/manufacturers"), refetchInterval: 20000 });
  if (error) return <ErrorBox error={error} />;
  if (isLoading) return <Loading />;
  const monitored = data!.filter((m) => (m.source_count ?? 0) > 0);
  const pending = data!.filter((m) => !(m.source_count ?? 0));
  return (
    <>
      <PageHead
        title="Manufacturer Monitor"
        lede={`${monitored.length} of ${data!.length} manufacturers have verified sources. The others are listed so sources can be added once their official URLs are verified.`}
        actions={<button className="btn" onClick={() => setAdding((a) => !a)}><Plus size={15} aria-hidden /> Add manufacturer</button>}
      />
      {adding && <div style={{ marginBottom: 16 }}><AddManufacturer onDone={() => setAdding(false)} /></div>}
      <Card title="Monitored" flush>
        <div className="table-wrap">
          <table className="data">
            <thead><tr><th>Manufacturer</th><th className="num">Sources</th><th>Health</th><th className="num">Models</th><th className="num">Open findings</th><th>Last scan</th></tr></thead>
            <tbody>
              {monitored.map((m) => (
                <tr key={m.id} className="clickable" onClick={() => navigate(`/manufacturers/${m.id}`)}>
                  <td><div className="cell-title">{m.name}</div><div className="cell-sub">{m.allowed_domains.join(", ")}</div></td>
                  <td className="num">{m.source_count}</td>
                  <td>{m.sources_with_errors ? <Status tone="critical" label={`${m.sources_with_errors} with errors`} /> : m.last_scan_at ? <Status tone="good" label="All healthy" /> : <Status tone="neutral" label="Not yet scanned" />}</td>
                  <td className="num">{m.model_count}</td>
                  <td className="num">{m.open_findings}</td>
                  <td className="small muted" title={fmtDateTime(m.last_scan_at)}>{fmtRelative(m.last_scan_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>
      <div style={{ height: 16 }} />
      <Card title="Awaiting verified sources" sub="No URLs are invented — add each official source after checking it." flush>
        <div className="table-wrap">
          <table className="data">
            <thead><tr><th>Manufacturer</th><th>Country</th><th>Allowed domains</th><th /></tr></thead>
            <tbody>
              {pending.map((m) => (
                <tr key={m.id} className="clickable" onClick={() => navigate(`/manufacturers/${m.id}`)}>
                  <td className="cell-title">{m.name}</td>
                  <td className="small">{m.country ?? "—"}</td>
                  <td className="small muted">{m.allowed_domains.length ? m.allowed_domains.join(", ") : "Not configured"}</td>
                  <td className="small"><Link to={`/manufacturers/${m.id}`} onClick={(e) => e.stopPropagation()}>Configure</Link></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>
    </>
  );
}

function AddManufacturer({ onDone }: { onDone: () => void }) {
  const qc = useQueryClient();
  const toast = useToast();
  const [name, setName] = useState("");
  const [country, setCountry] = useState("");
  const [domains, setDomains] = useState("");
  const m = useMutation({
    mutationFn: () => api.post<Manufacturer>("/manufacturers", {
      name, country: country || null, allowed_domains: domains.split(/[\s,]+/).filter(Boolean),
    }),
    onSuccess: (r) => { toast(`${r.name} added`); qc.invalidateQueries({ queryKey: ["manufacturers"] }); onDone(); },
    onError: (e) => toast(errMsg(e), true),
  });
  return (
    <Card title="Add manufacturer">
      <form className="form-grid" onSubmit={(e) => { e.preventDefault(); m.mutate(); }}>
        <label className="field">Name<input type="text" value={name} onChange={(e) => setName(e.target.value)} required /></label>
        <label className="field">Country<input type="text" value={country} onChange={(e) => setCountry(e.target.value)} /></label>
        <label className="field">Allowed domains <span className="hint">Comma-separated, e.g. example-moto.co.uk</span>
          <input type="text" value={domains} onChange={(e) => setDomains(e.target.value)} /></label>
        <div className="row" style={{ alignSelf: "end" }}><button className="btn primary" disabled={m.isPending}>Add</button><button type="button" className="btn" onClick={onDone}>Cancel</button></div>
      </form>
    </Card>
  );
}

export function ManufacturerDetail() {
  const { id } = useParams();
  const qc = useQueryClient();
  const toast = useToast();
  const navigate = useNavigate();
  const [adding, setAdding] = useState(false);
  const [domains, setDomains] = useState<string | null>(null);
  const { data: m, error, isLoading } = useQuery({
    queryKey: ["manufacturer", id], queryFn: () => api.get<Manufacturer>(`/manufacturers/${id}`),
    refetchInterval: (q) => (q.state.data?.sources?.some((s) => s.running) ? 3000 : 20000),
  });
  const { data: models } = useQuery({ queryKey: ["models", id], queryFn: () => api.get<ModelSummary[]>(`/models?manufacturer_id=${id}`) });
  const scan = useScanSource();
  const scanAll = useMutation({
    mutationFn: () => api.post<{ queued: number[] }>(`/scan-all?manufacturer_id=${id}`),
    onSuccess: (r) => { toast(`Queued ${r.queued.length} scan(s)`); qc.invalidateQueries(); }, onError: (e) => toast(errMsg(e), true),
  });
  const saveDomains = useMutation({
    mutationFn: (list: string[]) => api.patch<Manufacturer>(`/manufacturers/${id}`, { allowed_domains: list }),
    onSuccess: () => { toast("Allowed domains saved"); setDomains(null); qc.invalidateQueries(); }, onError: (e) => toast(errMsg(e), true),
  });
  if (error) return <ErrorBox error={error} />;
  if (isLoading || !m) return <Loading />;
  const sources = m.sources ?? [];
  return (
    <>
      <PageHead
        title={m.name}
        lede={<>{m.country}{m.website_url && <> · <a href={m.website_url} target="_blank" rel="noopener noreferrer">{m.website_url} <ExternalLink size={12} /></a></>}</>}
        actions={
          <>
            <button className="btn" onClick={() => setAdding((a) => !a)}><Plus size={15} aria-hidden /> Add source</button>
            <button className="btn primary" disabled={!sources.length || scanAll.isPending} onClick={() => scanAll.mutate()}><Play size={15} aria-hidden /> Scan all {m.name} sources</button>
          </>
        }
      />
      {adding && <div style={{ marginBottom: 16 }}><AddSourceForm manufacturerId={m.id} onDone={() => setAdding(false)} /></div>}
      <Card title="Sources" sub="Official URLs monitored for this manufacturer" flush>
        {sources.length === 0 ? (
          <Empty title="No sources yet">Set the allowed domains below, then add official, verified URLs.</Empty>
        ) : (
          <div className="table-wrap">
            <table className="data">
              <thead><tr><th>Source</th><th>Type</th><th>Market</th><th>Health</th><th>Last success</th><th /></tr></thead>
              <tbody>
                {sources.map((s) => (
                  <tr key={s.id} className="clickable" onClick={() => navigate(`/sources/${s.id}`)}>
                    <td><div className="cell-title">{s.name}</div><div className="cell-sub truncate">{s.url}</div></td>
                    <td className="small">{SOURCE_TYPE_LABELS[s.source_type] ?? s.source_type}</td>
                    <td><span className="badge">{s.market}</span></td>
                    <td><HealthStatus health={s.enabled ? s.health : "disabled"} running={s.running} title={s.last_error ?? undefined} /></td>
                    <td className="small muted">{fmtRelative(s.last_success_at)}</td>
                    <td onClick={(e) => e.stopPropagation()}><button className="btn sm" disabled={s.running || !s.enabled} onClick={() => scan.mutate({ id: s.id })}><Play size={13} aria-hidden /> Scan</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
      <div style={{ height: 16 }} />
      <div className="grid grid-2">
        <Card title="Allowed domains" sub="Requests for this manufacturer can only go to these domains (and their subdomains)">
          {domains === null ? (
            <div className="row">
              {m.allowed_domains.length ? m.allowed_domains.map((d) => <span key={d} className="badge outline mono">{d}</span>) : <span className="muted small">None configured</span>}
              <button className="btn sm" onClick={() => setDomains(m.allowed_domains.join(", "))}>Edit</button>
            </div>
          ) : (
            <form className="row" onSubmit={(e) => { e.preventDefault(); saveDomains.mutate(domains.split(/[\s,]+/).filter(Boolean)); }}>
              <input type="text" value={domains} onChange={(e) => setDomains(e.target.value)} style={{ flex: 1 }} aria-label="Allowed domains" />
              <button className="btn primary sm" disabled={saveDomains.isPending}>Save</button>
              <button type="button" className="btn sm" onClick={() => setDomains(null)}>Cancel</button>
            </form>
          )}
          {m.notes && <div style={{ marginTop: 12 }}><Callout tone="plain">{m.notes}</Callout></div>}
        </Card>
        <Card title="Models in catalogue" sub={`${models?.length ?? 0} recorded from official sources`} flush>
          {!models?.length ? <Empty title="No models recorded yet">Models are recorded from range and specification sources.</Empty> : (
            <div className="table-wrap" style={{ maxHeight: 360 }}>
              <table className="data">
                <thead><tr><th>Model</th><th>Latest MY</th><th>UK price</th></tr></thead>
                <tbody>
                  {models.map((x) => (
                    <tr key={x.id} className="clickable" onClick={() => navigate(`/specs/${x.id}`)}>
                      <td><div className="cell-title">{x.name}</div>{x.status !== "active" && <div className="cell-sub">Possibly discontinued</div>}</td>
                      <td className="small">{x.latest_model_year ?? "—"}</td>
                      <td className="small">{x.uk_price_text ?? "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      </div>
    </>
  );
}
