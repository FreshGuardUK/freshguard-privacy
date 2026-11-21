// UK-English formatting helpers.

const dtf = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" });
const df = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", year: "numeric" });

export function fmtDateTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  return isNaN(d.getTime()) ? "—" : dtf.format(d);
}

export function fmtDate(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  return isNaN(d.getTime()) ? "—" : df.format(d);
}

export function fmtRelative(iso: string | null | undefined): string {
  if (!iso) return "never";
  const d = new Date(iso).getTime();
  if (isNaN(d)) return "—";
  const s = Math.round((Date.now() - d) / 1000);
  const future = s < 0;
  const a = Math.abs(s);
  let out: string;
  if (a < 45) out = "just now";
  else if (a < 3600) out = `${Math.round(a / 60)} min`;
  else if (a < 86400) out = `${Math.round(a / 3600)} h`;
  else out = `${Math.round(a / 86400)} d`;
  if (out === "just now") return out;
  return future ? `in ${out}` : `${out} ago`;
}

export function fmtBytes(n: number | null | undefined): string {
  if (!n) return "0 B";
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

export function fmtNum(n: number | null | undefined): string {
  return (n ?? 0).toLocaleString("en-GB");
}

export function fmtMoney(usd: number): string {
  if (!usd) return "$0.00";
  return `$${usd.toFixed(usd < 1 ? 4 : 2)}`;
}

export function fmtDuration(ms: number | null | undefined): string {
  if (ms == null) return "—";
  if (ms < 1000) return `${ms} ms`;
  return `${(ms / 1000).toFixed(1)} s`;
}

export function hostOf(url: string | null | undefined): string {
  if (!url) return "";
  try { return new URL(url).host; } catch { return url; }
}

export const SOURCE_TYPE_LABELS: Record<string, string> = {
  model_range: "Model range", model_page: "Model page", spec_page: "Specifications", press_releases: "Press releases",
  news: "News", sitemap: "Sitemap", page: "Page",
};

export const UK_LABELS: Record<string, string> = {
  uk_official: "Official UK source",
  international_unconfirmed: "International — UK availability unconfirmed",
  unknown: "UK relevance unknown",
};
