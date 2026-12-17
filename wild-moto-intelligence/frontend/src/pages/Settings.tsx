import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { DatabaseBackup, Download, KeyRound, RotateCcw } from "lucide-react";
import { api, type AiUsage } from "../api";
import { Callout, Card, ErrorBox, Loading, PageHead, Status, errMsg, useToast } from "../components";
import { fmtBytes, fmtDateTime, fmtMoney, fmtNum } from "../format";

interface SettingsData {
  app: { version: string; data_dir: string; database_url: string; bind: string; user_agent: string; min_interval_seconds: number;
    max_retries: number; request_timeout_seconds: number; secret_store: string; missing_scans_before_discontinued: number };
  scheduling: { enabled: boolean; dispatch_minutes: number; scheduler_process_enabled: boolean };
  ai: { enabled: boolean; provider: string; model: string; monthly_budget_usd: number; max_output_tokens: number; keys_configured: Record<string, boolean> };
  notifications: { email_enabled: boolean; status: string; note: string };
}
interface Backup { name: string; size_bytes: number; created_at: string }

export default function Settings() {
  const qc = useQueryClient();
  const toast = useToast();
  const { data, error, isLoading } = useQuery({ queryKey: ["settings"], queryFn: () => api.get<SettingsData>("/settings") });
  const { data: usage } = useQuery({ queryKey: ["ai-usage"], queryFn: () => api.get<AiUsage & { recent: unknown[] }>("/ai/usage") });
  const { data: backups } = useQuery({ queryKey: ["backups"], queryFn: () => api.get<Backup[]>("/system/backups") });
  const [ai, setAi] = useState<SettingsData["ai"] | null>(null);
  const [key, setKey] = useState("");
  useEffect(() => { if (data && !ai) setAi(data.ai); }, [data, ai]);

  const schedule = useMutation({
    mutationFn: (enabled: boolean) => api.put("/settings/scheduling", { enabled }),
    onSuccess: () => { toast("Scheduling updated"); qc.invalidateQueries({ queryKey: ["settings"] }); }, onError: (e) => toast(errMsg(e), true),
  });
  const saveAi = useMutation({
    mutationFn: () => api.put("/settings/ai", { enabled: ai!.enabled, provider: ai!.provider, model: ai!.model, monthly_budget_usd: Number(ai!.monthly_budget_usd), max_output_tokens: Number(ai!.max_output_tokens) }),
    onSuccess: () => { toast("AI settings saved"); qc.invalidateQueries(); }, onError: (e) => toast(errMsg(e), true),
  });
  const saveKey = useMutation({
    mutationFn: () => api.post("/settings/ai/key", { provider: ai!.provider, api_key: key }),
    onSuccess: () => { setKey(""); toast("API key stored in the OS credential store"); qc.invalidateQueries(); }, onError: (e) => toast(errMsg(e), true),
  });
  const backup = useMutation({
    mutationFn: () => api.post<Backup>("/system/backups"),
    onSuccess: (b) => { toast(`Backup ${b.name} written`); qc.invalidateQueries({ queryKey: ["backups"] }); }, onError: (e) => toast(errMsg(e), true),
  });
  const restore = useMutation({
    mutationFn: (name: string) => api.post<{ safety_copy: string }>("/system/restore", { name, confirm: true }),
    onSuccess: (r) => { toast(`Restored. Previous database kept as ${r.safety_copy}`); qc.invalidateQueries(); }, onError: (e) => toast(errMsg(e), true),
  });

  if (error) return <ErrorBox error={error} />;
  if (isLoading || !data || !ai) return <Loading />;
  return (
    <>
      <PageHead title="Settings" lede="Scheduling, AI cost controls, backups and application information." />
      <div className="grid grid-2">
        <Card title="Scheduled monitoring">
          <div className="stack">
            <label className="check"><input type="checkbox" checked={data.scheduling.enabled} onChange={(e) => schedule.mutate(e.target.checked)} /> Run scheduled scans automatically</label>
            <div className="small ink-2">
              Every {data.scheduling.dispatch_minutes} minutes the app queues any source whose schedule is due (daily or weekly per source).
              A full re-scan of every source runs once a week — if the PC was off, it catches up within an hour of the
              app starting. A single failed scan shows as a warning and retries (1 h, 2 h, 4 h … up to the normal
              schedule); only repeated failures show as an error. Manual scans are always available.
            </div>
            {!data.scheduling.scheduler_process_enabled && <Callout tone="warning">The background scheduler is turned off in configuration (WMI_SCHEDULER_ENABLED=false).</Callout>}
          </div>
        </Card>

        <Card title="AI (optional)" sub="Off by default. Routine monitoring never uses AI.">
          <div className="stack">
            <label className="check"><input type="checkbox" checked={ai.enabled} onChange={(e) => setAi({ ...ai, enabled: e.target.checked })} /> Allow AI features (each operation still needs explicit approval)</label>
            <div className="form-grid">
              <label className="field">Provider
                <select value={ai.provider} onChange={(e) => setAi({ ...ai, provider: e.target.value })}>
                  <option value="anthropic">Anthropic</option><option value="openai">OpenAI (planned)</option><option value="openrouter">OpenRouter (planned)</option>
                </select>
              </label>
              <label className="field">Model<input type="text" value={ai.model} onChange={(e) => setAi({ ...ai, model: e.target.value })} /></label>
              <label className="field">Monthly budget (USD)<input type="number" min={0} step="0.5" value={ai.monthly_budget_usd} onChange={(e) => setAi({ ...ai, monthly_budget_usd: Number(e.target.value) })} /></label>
              <label className="field">Max output tokens per request<input type="number" min={100} step={100} value={ai.max_output_tokens} onChange={(e) => setAi({ ...ai, max_output_tokens: Number(e.target.value) })} /></label>
            </div>
            <div className="row"><button className="btn primary sm" onClick={() => saveAi.mutate()} disabled={saveAi.isPending}>Save AI settings</button></div>
            <hr className="divider" style={{ margin: "4px 0" }} />
            <form className="row" onSubmit={(e) => { e.preventDefault(); saveKey.mutate(); }}>
              <KeyRound size={15} className="muted" aria-hidden />
              <input type="password" autoComplete="off" placeholder={data.ai.keys_configured[ai.provider] ? "Key stored — enter a new one to replace" : `${ai.provider} API key`} value={key} onChange={(e) => setKey(e.target.value)} style={{ flex: 1 }} aria-label="API key" />
              <button className="btn sm" disabled={key.length < 10 || saveKey.isPending}>Store key</button>
            </form>
            <div className="small muted">
              {data.app.secret_store === "unavailable"
                ? "No secure credential store was detected on this system, so keys cannot be stored here. Set the WMI_SECRET_AI_API_KEY_<PROVIDER> environment variable instead."
                : `Keys go to the operating system's credential store (${data.app.secret_store}); they are never saved in the database, files or logs.`}
            </div>
            {usage && (
              <table className="data">
                <tbody>
                  <tr><td className="muted small">AI requests this month</td><td className="num">{fmtNum(usage.requests_this_month)}</td></tr>
                  <tr><td className="muted small">Input / output tokens</td><td className="num">{fmtNum(usage.by_model.reduce((a, b) => a + b.input_tokens, 0))} / {fmtNum(usage.by_model.reduce((a, b) => a + b.output_tokens, 0))}</td></tr>
                  <tr><td className="muted small">Estimated spend</td><td className="num">{fmtMoney(usage.month_spend_usd)}</td></tr>
                  <tr><td className="muted small">Remaining budget</td><td className="num">{fmtMoney(usage.remaining_budget_usd)}</td></tr>
                </tbody>
              </table>
            )}
            <div className="small muted">{usage?.generation_note}</div>
          </div>
        </Card>

        <Card title="Backups" sub="Automatic daily backup (last 14 kept) plus any you make here — manual backups are never deleted"
              right={<button className="btn sm primary" onClick={() => backup.mutate()} disabled={backup.isPending}><DatabaseBackup size={14} aria-hidden /> Back up now</button>} flush>
          {!backups?.length ? <div className="empty small">No backups yet.</div> : (
            <table className="data">
              <thead><tr><th>Backup</th><th>Size</th><th /></tr></thead>
              <tbody>
                {backups.map((b) => (
                  <tr key={b.name}>
                    <td><div className="cell-title mono small">{b.name}</div><div className="cell-sub">{fmtDateTime(b.created_at)}</div></td>
                    <td className="small">{fmtBytes(b.size_bytes)}</td>
                    <td style={{ whiteSpace: "nowrap" }}>
                      <a className="btn sm" href={`/api/system/backups/${encodeURIComponent(b.name)}`}><Download size={13} aria-hidden /></a>{" "}
                      <button className="btn sm" onClick={() => { if (confirm(`Restore ${b.name}? The current database is saved first as a safety copy.`)) restore.mutate(b.name); }}>
                        <RotateCcw size={13} aria-hidden /> Restore
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>

        <Card title="Notifications">
          <Status tone="neutral" label="Email notifications — planned (Phase 6)" />
          <div className="small muted" style={{ marginTop: 8 }}>{data.notifications.note}</div>
        </Card>

        <Card title="Application">
          <dl className="kv">
            <dt>Version</dt><dd>{data.app.version}</dd>
            <dt>Listening on</dt><dd className="mono">{data.app.bind}</dd>
            <dt>Data folder</dt><dd className="mono">{data.app.data_dir}</dd>
            <dt>Database</dt><dd className="mono">{data.app.database_url}</dd>
            <dt>User-Agent</dt><dd className="mono">{data.app.user_agent}</dd>
            <dt>Politeness delay</dt><dd>{data.app.min_interval_seconds}s per website (or robots.txt Crawl-delay if longer)</dd>
            <dt>Retries / timeout</dt><dd>{data.app.max_retries} retries · {data.app.request_timeout_seconds}s timeout</dd>
            <dt>Discontinued after</dt><dd>{data.app.missing_scans_before_discontinued} consecutive scans without a listing</dd>
          </dl>
          <div className="small muted" style={{ marginTop: 10 }}>Change these in the <span className="mono">.env</span> file (see <span className="mono">.env.example</span>) and restart.</div>
        </Card>
      </div>
    </>
  );
}
