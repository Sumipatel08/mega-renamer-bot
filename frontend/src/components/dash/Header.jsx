import { RefreshCw, Send } from "lucide-react";

const since = (iso) => {
  if (!iso || Number.isNaN(new Date(iso).getTime())) return "—";
  const seconds = Math.max(0, Math.floor((Date.now() - new Date(iso).getTime()) / 1000));
  const h = Math.floor(seconds / 3600), m = Math.floor((seconds % 3600) / 60);
  return h ? `${h}h ${m}m` : `${m}m ${seconds % 60}s`;
};

export default function Header({ status, onRefresh, loading, updated, stale }) {
  const state = !status ? "unknown" : status.running ? "online" : "offline";
  const label = state === "unknown" ? "Status unknown" : state === "online" ? "Bot online" : "Bot offline";
  return <header className="topbar">
    <div className="topbar-title"><span className="mobile-logo">M<span>.</span></span><span><b>Overview</b><small>Dashboard / Overview</small></span></div>
    <div className="topbar-actions">
      <div className={`status-badge ${state}`} data-testid="bot-status-badge"><span className="status-dot" /><span data-testid="bot-status-label">{label}{stale ? " · purana" : ""}</span><span className="uptime" data-testid="bot-uptime">Uptime {since(status?.started_at)}</span></div>
      {status?.username && <a href={`https://t.me/${status.username}`} target="_blank" rel="noreferrer" className="telegram-button" data-testid="open-bot-link" aria-label="Telegram bot kholo"><Send size={15} /><span>Bot kholo</span></a>}
      <button onClick={onRefresh} className="icon-button" data-testid="refresh-status-button" aria-label="Dashboard refresh karo" disabled={loading}><RefreshCw size={16} className={loading ? "spinning" : ""} /></button>
    </div>
    <span className="sr-only" aria-live="polite">{loading ? "Dashboard refresh ho raha hai" : updated ? `Last update ${updated.toLocaleTimeString()}` : "Dashboard data ka intezaar hai"}</span>
    {status && !status.running && status.error && <div className="status-error" data-testid="bot-error-banner">Bot status: {status.error}</div>}
  </header>;
}
