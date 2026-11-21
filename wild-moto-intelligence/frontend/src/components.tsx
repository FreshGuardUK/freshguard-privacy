import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { AlertTriangle, Ban, CheckCircle2, CircleDashed, CircleSlash, Info, Loader2, OctagonX, X } from "lucide-react";
import type { Finding, Health } from "./api";

// ---------- Status (reserved colours; always icon + label) ----------

type Tone = "good" | "warning" | "serious" | "critical" | "neutral";

const TONE_ICON: Record<Tone, ReactNode> = {
  good: <CheckCircle2 size={14} aria-hidden />,
  warning: <AlertTriangle size={14} aria-hidden />,
  serious: <Ban size={14} aria-hidden />,
  critical: <OctagonX size={14} aria-hidden />,
  neutral: <CircleDashed size={14} aria-hidden />,
};

export function Status({ tone, label, title }: { tone: Tone; label: string; title?: string }) {
  return (
    <span className={`status ${tone}`} title={title}>
      {TONE_ICON[tone]}
      {label}
    </span>
  );
}

const HEALTH: Record<Health, [Tone, string]> = {
  healthy: ["good", "Healthy"],
  warning: ["warning", "Warning"],
  error: ["critical", "Error"],
  blocked: ["serious", "Blocked by robots.txt"],
  never: ["neutral", "Not yet scanned"],
  disabled: ["neutral", "Disabled"],
};

export function HealthStatus({ health, running, title }: { health: Health; running?: boolean; title?: string }) {
  if (running) return <span className="status neutral"><Loader2 size={14} className="spin" aria-hidden />Scanning…</span>;
  const [tone, label] = HEALTH[health] ?? ["neutral", health];
  return <Status tone={tone} label={label} title={title} />;
}

const SCAN: Record<string, [Tone | "accent", string]> = {
  baseline: ["neutral", "Baseline stored"],
  changed: ["accent", "Changed"],
  unchanged: ["good", "Unchanged"],
  not_modified: ["good", "Not modified (304)"],
  error: ["critical", "Error"],
  blocked: ["serious", "Blocked"],
  interrupted: ["warning", "Interrupted"],
  running: ["neutral", "Running"],
};

export function ScanStatus({ status }: { status: string }) {
  if (status === "running") return <span className="status neutral"><Loader2 size={14} className="spin" aria-hidden />Running</span>;
  const [tone, label] = SCAN[status] ?? ["neutral", status];
  if (tone === "accent") return <span className="badge accent">{label}</span>;
  return <Status tone={tone} label={label} />;
}

export function Confidence({ level }: { level: Finding["confidence"] }) {
  const n = level === "high" ? 3 : level === "medium" ? 2 : 1;
  const label = level[0].toUpperCase() + level.slice(1);
  return (
    <span className="conf" title={`${label} confidence — see evidence`}>
      <span className="pips" aria-hidden>
        {[1, 2, 3].map((i) => <span key={i} className={`pip ${i <= n ? "on" : ""}`} />)}
      </span>
      {label}
    </span>
  );
}

export function ReviewStatus({ status }: { status: Finding["review_status"] }) {
  const map: Record<string, [Tone, string]> = {
    new: ["warning", "Needs review"], reviewed: ["good", "Reviewed"], actioned: ["good", "Actioned"], dismissed: ["neutral", "Dismissed"],
  };
  const [tone, label] = map[status];
  return <Status tone={tone} label={label} />;
}

// ---------- Layout primitives ----------

export function Card({ title, sub, right, children, flush, className }: {
  title?: ReactNode; sub?: ReactNode; right?: ReactNode; children: ReactNode; flush?: boolean; className?: string;
}) {
  return (
    <section className={`card ${className ?? ""}`}>
      {(title || right) && (
        <div className="card-head">
          <div>
            {title && <h2>{title}</h2>}
            {sub && <div className="sub">{sub}</div>}
          </div>
          {right && <div className="right">{right}</div>}
        </div>
      )}
      <div className={`card-body ${flush ? "flush" : ""}`}>{children}</div>
    </section>
  );
}

export function Stat({ label, value, of, context, icon }: { label: string; value: ReactNode; of?: ReactNode; context?: ReactNode; icon?: ReactNode }) {
  return (
    <div className="card stat">
      <div className="stat-label">{icon}{label}</div>
      <div className="stat-value">{value}{of !== undefined && <span className="of"> / {of}</span>}</div>
      {context && <div className="stat-context">{context}</div>}
    </div>
  );
}

export function PageHead({ title, lede, actions }: { title: string; lede?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="page-head">
      <div>
        <h1>{title}</h1>
        {lede && <div className="lede">{lede}</div>}
      </div>
      {actions && <div className="actions">{actions}</div>}
    </div>
  );
}

export function Empty({ title, children, icon }: { title: string; children?: ReactNode; icon?: ReactNode }) {
  return (
    <div className="empty">
      {icon}
      <h3>{title}</h3>
      {children && <div className="small">{children}</div>}
    </div>
  );
}

export function Loading({ label = "Loading…" }: { label?: string }) {
  return <div className="empty"><Loader2 className="spin" size={18} aria-hidden /> <div className="small">{label}</div></div>;
}

export function ErrorBox({ error }: { error: unknown }) {
  const msg = error instanceof Error ? error.message : String(error);
  return <div className="callout critical"><OctagonX size={16} aria-hidden /><div><strong>Could not load data.</strong> {msg}</div></div>;
}

export function Callout({ tone = "info", children }: { tone?: "info" | "warning" | "critical" | "good" | "plain"; children: ReactNode }) {
  const icon = tone === "warning" ? <AlertTriangle size={16} /> : tone === "critical" ? <OctagonX size={16} /> : tone === "good" ? <CheckCircle2 size={16} /> : <Info size={16} />;
  return <div className={`callout ${tone === "plain" ? "" : tone}`}>{icon}<div>{children}</div></div>;
}

export function Tabs<T extends string>({ value, onChange, tabs }: { value: T; onChange: (v: T) => void; tabs: [T, ReactNode][] }) {
  return (
    <div className="tabs" role="tablist">
      {tabs.map(([k, label]) => (
        <button key={k} role="tab" aria-selected={value === k} className={value === k ? "on" : ""} onClick={() => onChange(k)}>{label}</button>
      ))}
    </div>
  );
}

export function Drawer({ open, onClose, title, sub, children, footer }: {
  open: boolean; onClose: () => void; title: ReactNode; sub?: ReactNode; children: ReactNode; footer?: ReactNode;
}) {
  useEffect(() => {
    if (!open) return;
    const h = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, [open, onClose]);
  if (!open) return null;
  return (
    <>
      <div className="drawer-backdrop" onClick={onClose} />
      <aside className="drawer" role="dialog" aria-modal="true">
        <div className="drawer-head">
          <div style={{ flex: 1, minWidth: 0 }}>
            <h2 style={{ fontSize: 17 }}>{title}</h2>
            {sub && <div className="muted small" style={{ marginTop: 4 }}>{sub}</div>}
          </div>
          <button className="btn ghost sm" onClick={onClose} aria-label="Close"><X size={16} /></button>
        </div>
        <div className="drawer-body">{children}</div>
        {footer && <div className="drawer-foot">{footer}</div>}
      </aside>
    </>
  );
}

export function DisabledNote({ children }: { children: ReactNode }) {
  return <span className="status neutral"><CircleSlash size={14} aria-hidden />{children}</span>;
}

// ---------- Toasts ----------

interface Toast { id: number; text: string; error?: boolean }
const ToastCtx = createContext<(text: string, error?: boolean) => void>(() => {});

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const push = useCallback((text: string, error?: boolean) => {
    const id = Date.now() + Math.random();
    setToasts((t) => [...t, { id, text, error }]);
    setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), error ? 8000 : 4000);
  }, []);
  return (
    <ToastCtx.Provider value={push}>
      {children}
      <div className="toasts" aria-live="polite">
        {toasts.map((t) => <div key={t.id} className={`toast ${t.error ? "error" : ""}`}>{t.text}</div>)}
      </div>
    </ToastCtx.Provider>
  );
}

export const useToast = () => useContext(ToastCtx);

export function errMsg(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}

export function copyText(text: string): Promise<void> {
  if (navigator.clipboard?.writeText) return navigator.clipboard.writeText(text);
  const ta = document.createElement("textarea");
  ta.value = text;
  document.body.appendChild(ta);
  ta.select();
  document.execCommand("copy");
  ta.remove();
  return Promise.resolve();
}
