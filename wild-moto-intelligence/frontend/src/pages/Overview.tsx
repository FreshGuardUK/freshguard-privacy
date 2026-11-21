import { Link, useNavigate } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Activity, Building2, Bot, Factory, Inbox, Play, Radar, Wrench } from "lucide-react";
import { api, type Overview as OverviewData, type Source } from "../api";
import { Callout, Card, Confidence, Empty, ErrorBox, HealthStatus, Loading, PageHead, ScanStatus, Stat, errMsg, useToast } from "../components";
import { fmtDateTime, fmtMoney, fmtNum, fmtRelative } from "../format";

const CATEGORY_ORDER_LABEL: Record<string, string> = {
  new_model: "New model", new_model_year: "New model year", model_revision: "Model revision", special_edition: "Special edition",
  new_colour: "New colour", colour_removed: "Colour removed", pricing: "Pricing", discontinued: "Possibly discontinued",
  press_release: "Press release", engine_performance: "Engine / performance", chassis_suspension: "Chassis / suspension",
  electronics_technology: "Electronics / technology", equipment: "Equipment", spec_update: "Specification update",
  spec_conflict: "Specification conflict", page_added: "New page", page_updated: "Page updated", content_update: "Content update",
};

export default function Overview() {
  const qc = useQueryClient();
  const toast = useToast();
  const navigate = useNavigate();
  const { data, error, isLoading } = useQuery({
    queryKey: ["overview"], queryFn: () => api.get<OverviewData>("/overview"),
    refetchInterval: (q) => ((q.state.data?.scans.running.length ?? 0) > 0 ? 3000 : 15000),
  });
  const { data: sources } = useQuery({
    queryKey: ["sources"], queryFn: () => api.get<Source[]>("/sources"),
    refetchInterval: (q) => (q.state.data?.some((s) => s.running) ? 3000 : 20000),
  });
  const scanAll = useMutation({
    mutationFn: () => api.post<{ queued: number[]; skipped: number[] }>("/scan-all"),
    onSuccess: (r) => {
      toast(r.queued.length ? `Queued ${r.queued.length} source scan(s). Results appear as each finishes.` : "All sources are already queued or running.");
      qc.invalidateQueries();
    },
    onError: (e) => toast(errMsg(e), true),
  });

  if (isLoading) return <Loading />;
  if (error || !data) return <ErrorBox error={error} />;

  const h = data.sources.by_health;
  const problems = (h.error ?? 0) + (h.blocked ?? 0) + (h.warning ?? 0);
  const cats = Object.entries(data.findings.open_by_category).sort((a, b) => b[1] - a[1]);
  const maxCat = Math.max(1, ...cats.map(([, v]) => v));
  const sortedSources = [...(sources ?? [])].sort((a, b) => rank(a) - rank(b));

  return (
    <>
      <PageHead
        title="Overview"
        lede="Deterministic monitoring of official manufacturer sources. Every figure below comes from the local database."
        actions={
          <button className="btn primary" onClick={() => scanAll.mutate()} disabled={scanAll.isPending}>
            <Play size={15} aria-hidden /> Scan all sources now
          </button>
        }
      />

      {data.scans.total === 0 && (
        <div style={{ marginBottom: 16 }}>
          <Callout tone="info">
            <strong>No scans have run yet.</strong> Press <em>Scan all sources now</em> to fetch the verified Honda, Yamaha and
            Triumph sources. The first scan of each source stores a baseline; findings appear when later scans detect changes.
          </Callout>
        </div>
      )}

      <div className="grid grid-kpi" style={{ marginBottom: 16 }}>
        <Stat label="Manufacturers monitored" icon={<Factory size={14} />} value={data.manufacturers.monitored}
              of={data.manufacturers.total} context="with at least one enabled source" />
        <Stat label="Source health" icon={<Activity size={14} />} value={h.healthy ?? 0} of={data.sources.enabled}
              context={problems ? <HealthStatus health="error" title="Sources with errors, warnings or robots blocks" /> : <span>healthy · {h.never ?? 0} not yet scanned</span>} />
        <Stat label="Findings to review" icon={<Inbox size={14} />} value={fmtNum(data.findings.open)}
              context={`${fmtNum(data.findings.total)} recorded in total`} />
        <Stat label="Models in catalogue" icon={<Wrench size={14} />} value={fmtNum(data.models)} context="from official range and spec sources" />
        <Stat label="Dealerships" icon={<Building2 size={14} />} value={data.dealerships} context="configured for comparison" />
        <Stat label="AI spend this month" icon={<Bot size={14} />} value={fmtMoney(data.ai.month_spend_usd)}
              context={data.ai.enabled ? `budget ${fmtMoney(data.ai.monthly_budget_usd)} · estimate` : "AI disabled · monitoring is AI-free"} />
      </div>

      <div className="grid grid-main-side">
        <div className="stack">
          <Card title="Latest findings" sub="Newest first" right={<Link to="/intelligence" className="btn sm">Review all</Link>} flush>
            {data.recent_findings.length === 0 ? (
              <Empty title="No findings yet">Findings are raised when a scan after the baseline detects a meaningful change.</Empty>
            ) : (
              <div className="table-wrap">
                <table className="data">
                  <thead><tr><th>Finding</th><th>Category</th><th>Confidence</th><th>Detected</th></tr></thead>
                  <tbody>
                    {data.recent_findings.map((f) => (
                      <tr key={f.id} className="clickable" onClick={() => navigate(`/intelligence?finding=${f.id}`)}>
                        <td><div className="cell-title">{f.title}</div><div className="cell-sub">{f.source_name}</div></td>
                        <td><span className="badge">{f.category_label}</span></td>
                        <td><Confidence level={f.confidence} /></td>
                        <td className="muted small" title={fmtDateTime(f.detected_at)}>{fmtRelative(f.detected_at)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>

          <Card title="Recent scans" right={<Link to="/sources" className="btn sm">Source Library</Link>} flush>
            {data.recent_scans.length === 0 ? <Empty title="No scans yet" /> : (
              <div className="table-wrap">
                <table className="data">
                  <thead><tr><th>Source</th><th>Result</th><th className="num">Items</th><th className="num">Findings</th><th>Finished</th></tr></thead>
                  <tbody>
                    {data.recent_scans.map((s) => (
                      <tr key={s.id} className="clickable" onClick={() => navigate(`/sources/${s.source_id}?tab=scans`)}>
                        <td><div className="cell-title">{s.source_name}</div><div className="cell-sub">{s.manufacturer_name} · {s.trigger}</div></td>
                        <td><ScanStatus status={s.status} />{s.error_message && <div className="cell-sub truncate" title={s.error_message}>{s.error_message}</div>}</td>
                        <td className="num">{fmtNum(s.items_found)}</td>
                        <td className="num">{s.findings_created}</td>
                        <td className="muted small" title={fmtDateTime(s.finished_at)}>{fmtRelative(s.finished_at ?? s.started_at)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>
        </div>

        <div className="stack">
          <Card title="Open findings by category" sub={`${fmtNum(data.findings.open)} awaiting review`}>
            {cats.length === 0 ? <div className="muted small">Nothing awaiting review.</div> : (
              <div className="barlist">
                {cats.map(([k, v]) => (
                  <Link key={k} to={`/intelligence?category=${k}&status=new`} className="barlist-row" style={{ textDecoration: "none" }} title={`${CATEGORY_ORDER_LABEL[k] ?? k}: ${v}`}>
                    <span className="name">{CATEGORY_ORDER_LABEL[k] ?? k}</span>
                    <span className="track"><span className="fill" style={{ width: `${(v / maxCat) * 100}%`, display: "block" }} /></span>
                    <span className="val">{v}</span>
                  </Link>
                ))}
              </div>
            )}
          </Card>

          <Card title="Monitoring health" sub={data.scheduler.running ? "Scheduler running" : "Scheduler not running"}
                right={<Radar size={16} className="muted" aria-hidden />} flush>
            <div className="table-wrap">
              <table className="data">
                <tbody>
                  {sortedSources.map((s) => (
                    <tr key={s.id} className="clickable" onClick={() => navigate(`/sources/${s.id}`)}>
                      <td><div className="cell-title small">{s.name}</div><div className="cell-sub">Last success {fmtRelative(s.last_success_at)}</div></td>
                      <td style={{ textAlign: "right" }}><HealthStatus health={s.health} running={s.running} title={s.last_error ?? undefined} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {data.scheduler.jobs.length > 0 && (
              <div className="small muted" style={{ padding: "10px 16px", borderTop: "1px solid var(--border)" }}>
                Next scheduled check {fmtRelative(data.scheduler.jobs.find((j) => j.id === "dispatch_due")?.next_run_at)}
              </div>
            )}
          </Card>
        </div>
      </div>
    </>
  );
}

function rank(s: Source): number {
  if (s.running) return 0;
  return { error: 1, blocked: 2, warning: 3, never: 4, healthy: 5, disabled: 6 }[s.health] ?? 7;
}
