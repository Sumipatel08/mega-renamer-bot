import { useState } from "react";
import { BookOpen } from "lucide-react";
const TABS = {
  docker: ["cp backend/env.example backend/.env", "# TELEGRAM_BOT_TOKEN set karein", "docker compose up -d --build"],
  python: ["cd backend", "pip install -r requirements-bot.txt", "cp env.example .env", "python -m megabot"],
  env: ["TELEGRAM_BOT_TOKEN=<from @BotFather>", "OWNER_ID=<your Telegram user id>", "MONGO_URL=mongodb://localhost:27017", "DB_NAME=megabot", "SESSION_SECRET=<Fernet key>", "RUN_BOT=true   # false if bot runs elsewhere"],
  botfather: ["1. t.me/BotFather par /newbot bhejein", "2. Name aur username chunein", "3. Token ko TELEGRAM_BOT_TOKEN mein set karein", "4. Private bot chat mein /login email password bhejein", "5. /prefix set karein, phir /rename bhejein", "6. Owner /manager se accounts manage karein"],
};
export default function DeployGuide() {
  const [tab, setTab] = useState("docker");
  return <section className="panel resource-panel" data-testid="deploy-guide-panel"><div className="panel-heading"><div><div className="eyebrow">GETTING STARTED</div><h2>Setup &amp; deploy</h2><p>Apna bot ready karne ke quick steps.</p></div><span className="resource-icon"><BookOpen size={18} /></span></div>
    <div className="deploy-tabs" role="group" aria-label="Setup guide sections">{Object.keys(TABS).map((item) => <button key={item} onClick={() => setTab(item)} aria-pressed={tab === item} data-testid={`deploy-guide-tab-${item}`} className={tab === item ? "selected" : ""}>{item}</button>)}</div>
    <div className="code-header"><span><i /><i /><i /></span><span>{tab === "env" ? "ENVIRONMENT" : tab === "botfather" ? "BOTFATHER" : "TERMINAL"}</span></div><pre className="deploy-code" data-testid="deploy-guide-content">{TABS[tab].map((line) => (line.startsWith("#") || /^\d\./.test(line) ? line : `$ ${line}`)).join("\n")}</pre>
    <p className="deploy-note">MEGA sessions encrypted rehte hain; passwords save nahi hote. Owner private chat mein /manager use kar sakta hai.</p>
  </section>;
}
