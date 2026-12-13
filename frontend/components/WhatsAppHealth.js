"use client";
import { useEffect, useState } from "react";
import { api } from "../lib/api";

// Inbox banner: is the clinic's WhatsApp connected, and is WhatsApp limiting the number (warning / capped / timelock)?
export default function WhatsAppHealth() {
  const [h, setH] = useState(null);
  useEffect(() => {
    const load = () => api("/api/whatsapp/status").then(setH).catch(() => {});
    load(); const t = setInterval(load, 60000); return () => clearInterval(t);
  }, []);
  if (!h || !h.configured) return null;
  const usage = `${h.sent_hour} sent in the last hour (limit ${h.limit_hour})${h.queued ? `, ${h.queued} waiting` : ""}${h.held_24h ? `, ${h.held_24h} held back for safety in 24 h` : ""}`;
  if (h.level === "ok") return <div className="tiny muted" style={{ marginBottom: 8 }}>WhatsApp {h.number ? `+${h.number}` : ""}: connected, no limits. {usage}.</div>;
  const cls = h.level === "caution" ? "warn" : "err";
  return <div className={`alert ${cls}`}><b>WhatsApp {h.number ? `+${h.number}` : ""}:</b> {h.message || "not connected"} <span className="tiny">({usage})</span></div>;
}
