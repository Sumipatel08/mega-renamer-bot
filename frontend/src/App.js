import { useCallback, useEffect, useRef, useState } from "react";
import axios from "axios";
import { Activity, ArrowDownRight, ArrowUpRight, ChevronRight, CircleHelp, Command, LayoutDashboard, Radio, ShieldCheck } from "lucide-react";
import "@/App.css";
import Header from "@/components/dash/Header";
import StatsGrid from "@/components/dash/StatsGrid";
import JobsTable from "@/components/dash/JobsTable";
import LogFeed from "@/components/dash/LogFeed";
import CommandsPanel from "@/components/dash/CommandsPanel";
import DeployGuide from "@/components/dash/DeployGuide";

const API = `${(process.env.REACT_APP_BACKEND_URL || "").replace(/\/$/, "")}/api`;
const ENDPOINTS = ["status", "stats", "jobs", "logs", "commands"];
const NAMES = { status: "Bot status", stats: "Stats", jobs: "Jobs", logs: "Logs", commands: "Commands" };
const emptyData = Object.fromEntries(ENDPOINTS.map((key) => [key, null]));

export default function App() {
  const [data, setData] = useState(emptyData);
  const [failed, setFailed] = useState([]);
  const [loading, setLoading] = useState(true);
  const [updated, setUpdated] = useState(null);
  const inFlight = useRef(false);
  const mounted = useRef(false);

  const load = useCallback(async () => {
    if (inFlight.current) return;
    inFlight.current = true;
    setLoading(true);
    const results = await Promise.allSettled(ENDPOINTS.map((endpoint) => axios.get(`${API}/${endpoint}`, { timeout: 10000 })));
    if (mounted.current) {
      setData((previous) => {
        const next = { ...previous };
        results.forEach((result, index) => { if (result.status === "fulfilled") next[ENDPOINTS[index]] = result.value.data; });
        return next;
      });
      setFailed(ENDPOINTS.filter((_, index) => results[index].status === "rejected"));
      if (results.some((result) => result.status === "fulfilled")) setUpdated(new Date());
      setLoading(false);
    }
    inFlight.current = false;
  }, []);

  useEffect(() => {
    mounted.current = true;
    load();
    const timer = setInterval(load, 5000);
    return () => { mounted.current = false; clearInterval(timer); };
  }, [load]);

  return (
    <div className="dash" data-testid="dashboard-root">
      <aside className="sidebar" aria-label="Dashboard navigation">
        <a className="brand" href="#overview" aria-label="MEGA dashboard overview">
          <span className="brand-mark">M<span>.</span></span><span><strong>MEGA<span className="brand-accent">.</span></strong><small>RENAMER BOT</small></span>
        </a>
        <div className="nav-caption">WORKSPACE</div>
        <nav className="side-nav">
          <a className="nav-active" href="#overview" data-testid="nav-overview"><LayoutDashboard size={17} /> Overview <ChevronRight size={15} className="nav-arrow" /></a>
          <a href="#jobs" data-testid="nav-jobs"><Activity size={17} /> Rename jobs</a>
          <a href="#activity" data-testid="nav-activity"><Radio size={17} /> Activity logs</a>
          <a href="#commands" data-testid="nav-commands"><Command size={17} /> Bot commands</a>
          <a href="#setup" data-testid="nav-setup"><CircleHelp size={17} /> Setup guide</a>
        </nav>
        <div className="sidebar-footer"><ShieldCheck size={17} /><span>YOUR CONTROL ROOM<small>Sab kuch ek jagah.</small></span></div>
      </aside>
      <div className="main-shell">
        <Header status={data.status} onRefresh={load} loading={loading} updated={updated} stale={failed.includes("status")} />
        <main className="content" id="overview">
          <div className="welcome-row"><div><div className="eyebrow"><span className="eyebrow-line" /> YOUR WORKSPACE</div><h1 data-testid="dashboard-title">Sab kuch, <em>ek nazar mein.</em></h1><p>Bot ki activity aur performance, ek hi jagah.</p></div><span className="overview-tag"><span /> DASHBOARD OVERVIEW</span></div>
          {failed.length > 0 && <div className="connection-banner" role="status" data-testid="connection-error">Connection issue: {failed.map((key) => NAMES[key]).join(", ")} update nahi hua. {failed.some((key) => data[key] !== null) ? "Pichla data dikh raha hai; woh purana ho sakta hai." : "Dobara refresh karke dekhein."}</div>}
          <section className="hero-card" aria-label="Bot overview">
            <div className="hero-copy"><div className="hero-kicker"><span className="live-dot" /> YOUR BOT, AT A GLANCE</div><h2>Control mein raho.<br /><span>Updates ke saath.</span></h2><p>Aapke MEGA renamer ki activity, status aur recent jobs — sab yahin milenge.</p><a href="#jobs" className="hero-link">Recent jobs dekho <ArrowUpRight size={16} /></a></div>
            <div className="hero-art" aria-hidden="true"><div className="hero-orbit orbit-one" /><div className="hero-orbit orbit-two" /><div className="hero-core"><span>M</span><i /></div><span className="art-label art-label-top"><span /> SYSTEM OVERVIEW</span><span className="art-label art-label-bottom">MEGA RENAMER <ArrowDownRight size={13} /></span></div>
          </section>
          <div className="section-heading stats-heading"><div><div className="eyebrow">THE BIG PICTURE</div><h2>Performance overview</h2></div><span>All-time stats</span></div>
          <StatsGrid stats={data.stats} />
          <div className="dashboard-grid"><div id="jobs"><JobsTable jobs={data.jobs} failed={failed.includes("jobs")} /></div><div id="activity"><LogFeed logs={data.logs} failed={failed.includes("logs")} /></div></div>
          <div className="resource-heading"><div><div className="eyebrow">EVERYTHING YOU NEED</div><h2>Quick resources</h2><p>Commands aur setup details, jab bhi zaroorat ho.</p></div></div>
          <div className="resources-grid"><div id="commands"><CommandsPanel commands={data.commands} failed={failed.includes("commands")} /></div><div id="setup"><DeployGuide /></div></div>
          <footer className="page-footer"><span>MEGA RENAMER <b>✦</b> CONTROL ROOM</span><span>Aapke workflow ke liye.</span></footer>
        </main>
      </div>
    </div>
  );
}
