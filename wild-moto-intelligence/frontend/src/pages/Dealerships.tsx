import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ExternalLink, Plus, Trash2 } from "lucide-react";
import { api, type Dealership, type Manufacturer } from "../api";
import { Callout, Card, Empty, ErrorBox, Loading, PageHead, errMsg, useToast } from "../components";
import { fmtDate } from "../format";

const EMPTY = { name: "", website_url: "", brands: [] as string[], crawl_paths: "", max_pages: "200", notes: "" };

export default function Dealerships() {
  const qc = useQueryClient();
  const toast = useToast();
  const [form, setForm] = useState(EMPTY);
  const [editing, setEditing] = useState<number | null>(null);
  const [showForm, setShowForm] = useState(false);
  const { data, error, isLoading } = useQuery({ queryKey: ["dealerships"], queryFn: () => api.get<Dealership[]>("/dealerships") });
  const { data: manufacturers } = useQuery({ queryKey: ["manufacturers"], queryFn: () => api.get<Manufacturer[]>("/manufacturers") });
  const save = useMutation({
    mutationFn: () => {
      const body = {
        name: form.name, website_url: form.website_url, brands: form.brands,
        crawl_paths: form.crawl_paths.split(/[\s,]+/).filter(Boolean), max_pages: Number(form.max_pages), notes: form.notes || null,
      };
      return editing ? api.patch<Dealership>(`/dealerships/${editing}`, body) : api.post<Dealership>("/dealerships", body);
    },
    onSuccess: (d) => { toast(`${d.name} saved`); setForm(EMPTY); setEditing(null); setShowForm(false); qc.invalidateQueries({ queryKey: ["dealerships"] }); qc.invalidateQueries({ queryKey: ["overview"] }); },
    onError: (e) => toast(errMsg(e), true),
  });
  const remove = useMutation({
    mutationFn: (id: number) => api.del(`/dealerships/${id}`),
    onSuccess: () => { toast("Dealership removed"); qc.invalidateQueries({ queryKey: ["dealerships"] }); },
    onError: (e) => toast(errMsg(e), true),
  });
  const edit = (d: Dealership) => {
    setEditing(d.id); setShowForm(true);
    setForm({ name: d.name, website_url: d.website_url, brands: d.brands, crawl_paths: d.crawl_paths.join(", "), max_pages: String(d.max_pages), notes: d.notes ?? "" });
  };
  const toggleBrand = (slug: string) => setForm((f) => ({ ...f, brands: f.brands.includes(slug) ? f.brands.filter((b) => b !== slug) : [...f.brands, slug] }));
  const nameOf = (slug: string) => manufacturers?.find((m) => m.slug === slug)?.name ?? slug;

  return (
    <>
      <PageHead
        title="Dealership Audits"
        lede="Dealerships whose websites will be compared with the central manufacturer database."
        actions={<button className="btn primary" onClick={() => { setShowForm((s) => !s); setEditing(null); setForm(EMPTY); }}><Plus size={15} aria-hidden /> Add dealership</button>}
      />
      <div style={{ marginBottom: 16 }}>
        <Callout tone="info">
          <strong>Website audits are the next phase (Phase 4) and are not available yet.</strong> You can record dealerships now —
          their brands and in-scope paths will drive the first audits. Audits will only crawl public pages on the dealership's own domain,
          and a model missing from a dealer site will be reported as a <em>possible</em> gap, never automatically as an error.
        </Callout>
      </div>
      {showForm && (
        <div style={{ marginBottom: 16 }}>
          <Card title={editing ? "Edit dealership" : "Add dealership"}>
            <form className="stack" onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>
              <div className="form-grid">
                <label className="field">Dealership name<input type="text" required maxLength={200} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></label>
                <label className="field">Website URL<input type="url" required placeholder="https://www.example-motorcycles.co.uk/" value={form.website_url} onChange={(e) => setForm({ ...form, website_url: e.target.value })} /></label>
                <label className="field">In-scope paths <span className="hint">Comma-separated, e.g. /new-bikes, /news</span>
                  <input type="text" value={form.crawl_paths} onChange={(e) => setForm({ ...form, crawl_paths: e.target.value })} /></label>
                <label className="field">Page limit per audit<input type="number" min={1} max={5000} value={form.max_pages} onChange={(e) => setForm({ ...form, max_pages: e.target.value })} /></label>
              </div>
              <div className="field">Brands represented
                <div className="row" style={{ marginTop: 4 }}>
                  {manufacturers?.map((m) => (
                    <label key={m.slug} className="check small" style={{ minWidth: 150 }}>
                      <input type="checkbox" checked={form.brands.includes(m.slug)} onChange={() => toggleBrand(m.slug)} /> {m.name}
                    </label>
                  ))}
                </div>
              </div>
              <label className="field">Notes<textarea rows={2} value={form.notes} onChange={(e) => setForm({ ...form, notes: e.target.value })} /></label>
              <div className="row"><button className="btn primary" disabled={save.isPending}>Save dealership</button><button type="button" className="btn" onClick={() => { setShowForm(false); setEditing(null); }}>Cancel</button></div>
            </form>
          </Card>
        </div>
      )}
      {error ? <ErrorBox error={error} /> : isLoading ? <Loading /> : (
        <Card flush>
          {!data!.length ? <Empty title="No dealerships yet">Add the dealerships you manage to prepare them for comparison.</Empty> : (
            <div className="table-wrap">
              <table className="data">
                <thead><tr><th>Dealership</th><th>Brands</th><th>In-scope paths</th><th>Last audit</th><th>Added</th><th /></tr></thead>
                <tbody>
                  {data!.map((d) => (
                    <tr key={d.id}>
                      <td><div className="cell-title">{d.name}</div><div className="cell-sub"><a href={d.website_url} target="_blank" rel="noopener noreferrer">{d.domain} <ExternalLink size={11} /></a></div></td>
                      <td className="small">{d.brands.map(nameOf).join(", ") || "—"}</td>
                      <td className="small mono">{d.crawl_paths.join(", ") || "whole site (within limits)"}</td>
                      <td className="small muted">{d.last_audit_at ? fmtDate(d.last_audit_at) : "Not audited (Phase 4)"}</td>
                      <td className="small muted">{fmtDate(d.created_at)}</td>
                      <td style={{ whiteSpace: "nowrap" }}>
                        <button className="btn sm" onClick={() => edit(d)}>Edit</button>{" "}
                        <button className="btn sm danger" onClick={() => { if (confirm(`Remove ${d.name}?`)) remove.mutate(d.id); }} aria-label={`Remove ${d.name}`}><Trash2 size={13} /></button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      )}
    </>
  );
}
