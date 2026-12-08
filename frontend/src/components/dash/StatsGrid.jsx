import { ArrowUpRight, FileCheck2, FolderSync, UsersRound, Zap } from "lucide-react";
const fmt = (value) => value == null ? "—" : Number(value).toLocaleString();
export default function StatsGrid({ stats }) {
  const cards = [
    { id: "total-renamed", label: "Files renamed", value: fmt(stats?.renamed), note: stats ? `${fmt(stats.failed)} failed` : "Data ka intezaar", Icon: FileCheck2, tone: "rose" },
    { id: "total-jobs", label: "Rename jobs", value: fmt(stats?.jobs), note: "Ab tak ke jobs", Icon: FolderSync, tone: "violet" },
    { id: "active-users", label: "Authorized users", value: fmt(stats?.authorized), note: stats ? `${fmt(stats.users)} total users` : "Data ka intezaar", Icon: UsersRound, tone: "blue" },
    { id: "avg-speed", label: "Average speed", value: fmt(stats?.avg_speed), unit: "files/s", note: stats ? `Peak ${fmt(stats.max_speed)} files/s` : "Data ka intezaar", Icon: Zap, tone: "amber" },
  ];
  return <section className="stats-grid" aria-label="Performance statistics">{cards.map(({ id, label, value, unit, note, Icon, tone }) => <div className="stat-card" key={id} data-testid={`stat-card-${id}`}><div className="stat-top"><span className={`stat-icon ${tone}`}><Icon size={18} /></span><ArrowUpRight size={15} className="stat-arrow" /></div><div className="stat-value" data-testid={`stat-value-${id}`}>{value} {unit && <small>{unit}</small>}</div><div className="stat-label">{label}</div><div className="stat-note">{note}</div></div>)}</section>;
}
