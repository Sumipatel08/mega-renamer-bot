import { useState } from "react";
import { Pause, Play, Radio } from "lucide-react";
const LEVELS = ["ALL", "INFO", "WARN", "ERROR"];
export default function LogFeed({ logs, failed }) {
  const [level, setLevel] = useState("ALL");
  const [paused, setPaused] = useState(null);
  const source = paused ?? logs;
  const rows = (source || []).filter((log) => level === "ALL" || log.level === level);
  return <section className="panel log-panel" data-testid="live-log-panel"><div className="panel-heading"><div><div className="eyebrow">WHAT'S HAPPENING</div><h2>Activity logs</h2><p>Bot ke latest updates.</p></div><span className="live-label"><Radio size={13} /> {paused !== null ? "PAUSED" : failed ? "ISSUE" : logs === null ? "LOADING" : "LIVE"}</span></div>
    <div className="log-controls"><div className="level-filters" role="group" aria-label="Log level filter">{LEVELS.map((item) => <button key={item} onClick={() => setLevel(item)} aria-pressed={level === item} data-testid={`log-level-${item.toLowerCase()}`} className={level === item ? "selected" : ""}>{item === "ALL" ? "Sabhi" : item}</button>)}</div><button className="pause-button" onClick={() => setPaused(paused !== null ? null : (logs || []))} data-testid="log-pause-toggle">{paused !== null ? <><Play size={13} /> Resume</> : <><Pause size={13} /> Pause</>}</button></div>
    {failed && logs !== null && <p className="inline-stale">Logs update nahi hue; pichla data dikh raha hai.</p>}
    <div className="log-feed" data-testid="log-feed">{rows.map((log) => <div className="log-row" key={log.id}><span className="log-time">{new Date(log.ts).toLocaleTimeString()}</span><span className={`log-level ${log.level}`}>{log.level}</span><span className="log-message">{log.msg}</span></div>)}{!rows.length && <p className="log-empty" data-testid="logs-empty-state">{source === null ? (failed ? "Logs load nahi hue." : "Logs load ho rahe hain…") : source.length ? "Is filter mein koi log nahi hai." : "Abhi koi activity nahi hai."}</p>}</div><div className="panel-footer"><span><i className="footer-dot" /> {paused !== null ? "Updates paused" : "Auto refresh on"}</span><span>Har 5 sec</span></div>
  </section>;
}
