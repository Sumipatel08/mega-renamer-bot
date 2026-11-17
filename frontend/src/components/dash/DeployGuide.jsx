import { useState } from "react";

const TABS = {
  docker: ["cp backend/.env.example backend/.env", "# set TELEGRAM_BOT_TOKEN, SESSION_SECRET", "docker compose up -d --build"],
  python: [
    "cd backend",
    'pip install "python-telegram-bot==21.6" pycryptodome httpx motor cryptography python-dotenv',
    "cp .env.example .env",
    "python -m megabot",
  ],
  env: [
    "TELEGRAM_BOT_TOKEN=<from @BotFather>",
    "MONGO_URL=mongodb://localhost:27017",
    "DB_NAME=megabot",
    "SESSION_SECRET=<Fernet.generate_key()>",
    "RUN_BOT=true   # false if bot runs elsewhere",
  ],
  botfather: ["1. Open t.me/BotFather → /newbot", "2. Pick a name + username", "3. Copy token into TELEGRAM_BOT_TOKEN", "4. Start bot, send /login email password"],
};

export default function DeployGuide() {
  const [tab, setTab] = useState("docker");
  return (
    <section className="panel p-5" data-testid="deploy-guide-panel">
      <h2 className="text-lg font-bold tracking-tight mb-4">Setup &amp; deploy</h2>
      <div className="flex gap-1 mb-4 border-b border-slate-800">
        {Object.keys(TABS).map((t) => (
          <button key={t} onClick={() => setTab(t)} data-testid={`deploy-guide-tab-${t}`}
            className={`px-3 py-2 text-sm capitalize -mb-px border-b-2 transition-colors ${tab === t ? "border-rose-500 text-white" : "border-transparent text-slate-500 hover:text-slate-300"}`}>{t}</button>
        ))}
      </div>
      <pre className="bg-[#030712] border border-slate-800 rounded-xl mono text-xs p-4 text-sky-300 overflow-x-auto scroll-thin" data-testid="deploy-guide-content">
        {TABS[tab].map((l) => (l.startsWith("#") || /^\d\./.test(l) ? l : `$ ${l}`)).join("\n")}
      </pre>
      <p className="text-xs text-slate-500 mt-3">You don't create a new MEGA account. Each user logs in with their own existing account. Passwords are never stored, only an encrypted session.</p>
    </section>
  );
}
