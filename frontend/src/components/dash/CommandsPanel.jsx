import { useEffect, useState } from "react";
import { Check, Command, Copy } from "lucide-react";
const DESCRIPTIONS = {
  login: "MEGA mein login karein", prefix: "Rename prefix set karein", rename: "Files rename karein", logout: "MEGA session band karein", settings: "Settings dekhein", folder: "Folder rename on/off", swap: "Purana naam rakhein ya hataayein", id: "Apni Telegram ID dekhein", start: "Bot help dekhein",
  manager: "Account aur file manager kholein", addaccount: "MEGA account connect karein", newaccount: "Email se naya account banaayein", newjob: "Naye account mein folder copy karein", autocreate: "Har folder ke liye account banaayein", cancelauto: "Automatic job rokein", jobsettings: "Rename options chunein", verified: "Verified account connect karein", resumejob: "Waiting folder job resume karein", cancelnewaccount: "Pending signup cancel karein", accounts: "Accounts dekhein ya badlein", folders: "MEGA folders aur files dekhein", newfolder: "Naya folder banaayein", auto: "Automatic account selection on/off", search: "Accounts mein search karein", saveprefix: "Imported folders ka prefix set karein", renameactive: "Selected account ki files rename karein", status: "Active account dekhein", wallpaper: "Wallpaper dekhein", auth: "User ko access dein", unauth: "User ka access hataayein", users: "Allowed users dekhein", stats: "Bot statistics dekhein",
};
export default function CommandsPanel({ commands, failed }) {
  const [copied, setCopied] = useState(null);
  const [copyError, setCopyError] = useState(false);
  useEffect(() => {
    if (!copied) return undefined;
    const timer = setTimeout(() => setCopied(null), 2000);
    return () => clearTimeout(timer);
  }, [copied]);
  const copy = async (command) => {
    try { await navigator.clipboard.writeText(`/${command}`); setCopied(command); setCopyError(false); }
    catch { setCopied(null); setCopyError(true); }
  };
  return <section className="panel resource-panel" data-testid="bot-commands-panel"><div className="panel-heading"><div><div className="eyebrow">SHORTCUTS</div><h2>Bot commands</h2><p>Command copy karke Telegram par bhejein.</p></div><span className="resource-icon"><Command size={18} /></span></div>
    {failed && commands !== null && <p className="inline-stale">Commands update nahi hue; pichla data dikh raha hai.</p>}
    <span className="sr-only" role="status">{copied ? `/${copied} copy ho gaya` : ""}</span>
    {copyError && <p className="inline-stale" role="alert">Copy nahi hua. Command manually select karein.</p>}
    <div className="command-list">{(commands || []).filter((item) => item.command !== "help").map(({ command, description }) => <button key={command} onClick={() => copy(command)} data-testid={`copy-command-btn-${command}`} className="command-row" aria-label={`/${command} copy karein`}><span><strong>/{command}</strong><small>{DESCRIPTIONS[command] || description}</small></span>{copied === command ? <Check size={16} className="copied" /> : <Copy size={16} />}</button>)}
      {commands === null && <p className="resource-empty">{failed ? "Commands load nahi hue." : "Commands load ho rahe hain…"}</p>}{commands?.length === 0 && <p className="resource-empty">Abhi koi command available nahi hai.</p>}</div>
  </section>;
}
