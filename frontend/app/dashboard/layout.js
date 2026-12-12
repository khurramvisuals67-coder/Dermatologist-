"use client";
import { useEffect, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { api, getToken, setToken } from "../../lib/api";

const NAV = [
  ["/dashboard", "Overview"], ["/dashboard/inbox", "Inbox"], ["/dashboard/appointments", "Appointments"], ["/dashboard/patients", "Patients"],
  ["/dashboard/plans", "Treatment plans"], ["/dashboard/schedule", "Schedule"], ["/dashboard/notifications", "Notifications"],
  ["/dashboard/analytics", "Analytics"], ["/dashboard/content-review", "Content review"], ["/dashboard/settings", "Settings"],
];

export default function DashLayout({ children }) {
  const path = usePathname(); const router = useRouter(); const [ready, setReady] = useState(false); const [unread, setUnread] = useState(0); const [inbox, setInbox] = useState({ unread: 0, ai_enabled: true });
  useEffect(() => { if (!getToken()) router.replace("/login"); else setReady(true); }, [router]);
  useEffect(() => {
    if (!ready) return;
    const load = () => api("/api/notifications?unread=true").then((n) => setUnread(n.length)).catch(() => {});
    load(); const t = setInterval(load, 30000); return () => clearInterval(t);
  }, [ready, path]);
  useEffect(() => {
    if (!ready) return;
    const load = () => api("/api/inbox/counts").then(setInbox).catch(() => {});
    load(); const t = setInterval(load, 6000); return () => clearInterval(t);
  }, [ready]);
  async function toggleAi() { try { const r = await api("/api/ai", { method: "PUT", body: { enabled: !inbox.ai_enabled } }); setInbox((s) => ({ ...s, ai_enabled: r.enabled })); } catch {} }
  if (!ready) return null;
  return (
    <div className="shell">
      <nav className="side">
        <div className="logo">ClinicFlow AI<small>Dr. Sidra Arif</small></div>
        {NAV.map(([href, label]) => (
          <Link key={href} href={href} className={path === href || (href !== "/dashboard" && path.startsWith(href)) ? "on" : ""}>
            {label}{label === "Notifications" && unread > 0 && <span className="badge">{unread}</span>}{label === "Inbox" && inbox.unread > 0 && <span className="badge">{inbox.unread}</span>}
          </Link>
        ))}
        <div className="spacer" />
        <button className={`ai-global ${inbox.ai_enabled ? "on" : "off"}`} onClick={toggleAi} title="Global AI switch: pauses every AI answer without changing any conversation's mode">
          <span className="dot" />AI {inbox.ai_enabled ? "is ON" : "is OFF"}<small>{inbox.ai_enabled ? "click to pause all" : "click to resume"}</small></button>
        <Link href="/chat">Patient chat ↗</Link>
        <a href="#" onClick={(e) => { e.preventDefault(); setToken(null); router.push("/login"); }}>Sign out</a>
      </nav>
      <main className="main">{children}</main>
    </div>
  );
}
