import { useEffect, useState } from "react";
import { NavLink, Route, Routes, useLocation } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import {
  Building2, Database, Factory, Gauge, Library, Moon, PenLine, Settings as SettingsIcon, Sparkles, Sun, Wrench,
} from "lucide-react";
import { api, type Overview as OverviewData } from "./api";
import Overview from "./pages/Overview";
import Manufacturers, { ManufacturerDetail } from "./pages/Manufacturers";
import Intelligence from "./pages/Intelligence";
import Dealerships from "./pages/Dealerships";
import ContentStudio from "./pages/ContentStudio";
import Specs from "./pages/Specs";
import Sources, { SourceDetail } from "./pages/Sources";
import Settings from "./pages/Settings";

const NAV: { to: string; label: string; icon: typeof Gauge; countKey?: "open" }[] = [
  { to: "/", label: "Overview", icon: Gauge },
  { to: "/manufacturers", label: "Manufacturer Monitor", icon: Factory },
  { to: "/intelligence", label: "New Model Intelligence", icon: Sparkles, countKey: "open" },
  { to: "/dealerships", label: "Dealership Audits", icon: Building2 },
  { to: "/content", label: "Content Studio", icon: PenLine },
  { to: "/specs", label: "Technical Specifications", icon: Wrench },
  { to: "/sources", label: "Source Library", icon: Library },
  { to: "/settings", label: "Settings", icon: SettingsIcon },
];

type Theme = "system" | "light" | "dark";

function useTheme(): [Theme, () => void] {
  const [theme, setTheme] = useState<Theme>(() => {
    try { return (localStorage.getItem("wmi-theme") as Theme) || "system"; } catch { return "system"; }
  });
  useEffect(() => {
    const root = document.documentElement;
    if (theme === "system") delete root.dataset.theme; else root.dataset.theme = theme;
    try { if (theme === "system") localStorage.removeItem("wmi-theme"); else localStorage.setItem("wmi-theme", theme); } catch { /* storage unavailable */ }
  }, [theme]);
  const next = () => setTheme((t) => {
    const sysDark = window.matchMedia("(prefers-color-scheme: dark)").matches;
    const current = t === "system" ? (sysDark ? "dark" : "light") : t;
    return current === "dark" ? "light" : "dark";
  });
  return [theme, next];
}

function crumbFor(path: string): string {
  const hit = NAV.filter((n) => n.to !== "/" && path.startsWith(n.to)).sort((a, b) => b.to.length - a.to.length)[0];
  return hit ? hit.label : "Overview";
}

export default function App() {
  const [theme, toggleTheme] = useTheme();
  const location = useLocation();
  const { data: overview } = useQuery({
    queryKey: ["overview"], queryFn: () => api.get<OverviewData>("/overview"), refetchInterval: 15_000,
  });
  const isDark = theme === "dark" || (theme === "system" && typeof window !== "undefined" && window.matchMedia("(prefers-color-scheme: dark)").matches);

  return (
    <div className="app">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-mark"><Database size={16} aria-hidden /></div>
          <div>
            <div className="brand-name">Wild Moto Intelligence</div>
            <div className="brand-sub">Manufacturer &amp; dealership content monitor</div>
          </div>
        </div>
        <nav className="nav" aria-label="Main">
          <div className="nav-label">Monitor</div>
          {NAV.slice(0, 4).map((n) => <NavItem key={n.to} {...n} count={n.countKey ? overview?.findings.open : undefined} />)}
          <div className="nav-label">Content</div>
          {NAV.slice(4, 6).map((n) => <NavItem key={n.to} {...n} />)}
          <div className="nav-label">System</div>
          {NAV.slice(6).map((n) => <NavItem key={n.to} {...n} />)}
        </nav>
        <div className="sidebar-foot">
          Local app · data stays on this computer<br />Routine monitoring uses no AI.
        </div>
      </aside>
      <div className="main">
        <header className="topbar">
          <div className="crumbs">{crumbFor(location.pathname)}</div>
          <div className="spacer" />
          {overview && overview.scans.running.length > 0 && (
            <span className="badge accent" title="Scans queued or running">{overview.scans.running.length} scan(s) in progress</span>
          )}
          <button className="btn ghost sm" onClick={toggleTheme} aria-label={isDark ? "Switch to light theme" : "Switch to dark theme"} title="Toggle theme">
            {isDark ? <Sun size={16} /> : <Moon size={16} />}
          </button>
        </header>
        <main className="content">
          <Routes>
            <Route path="/" element={<Overview />} />
            <Route path="/manufacturers" element={<Manufacturers />} />
            <Route path="/manufacturers/:id" element={<ManufacturerDetail />} />
            <Route path="/intelligence" element={<Intelligence />} />
            <Route path="/dealerships" element={<Dealerships />} />
            <Route path="/content" element={<ContentStudio />} />
            <Route path="/specs" element={<Specs />} />
            <Route path="/specs/:id" element={<Specs />} />
            <Route path="/sources" element={<Sources />} />
            <Route path="/sources/:id" element={<SourceDetail />} />
            <Route path="/settings" element={<Settings />} />
            <Route path="*" element={<div className="empty"><h3>Page not found</h3></div>} />
          </Routes>
        </main>
      </div>
    </div>
  );
}

function NavItem({ to, label, icon: Icon, count }: { to: string; label: string; icon: typeof Gauge; count?: number }) {
  return (
    <NavLink to={to} end={to === "/"} className={({ isActive }) => (isActive ? "active" : "")}>
      <Icon size={16} aria-hidden />
      {label}
      {count ? <span className="count">{count}</span> : null}
    </NavLink>
  );
}
