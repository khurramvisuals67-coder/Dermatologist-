"use client";
import { useEffect, useState } from "react";
import { api } from "../lib/api";

// "Click to chat" (wa.me): the patient writes first, which is what keeps the clinic number safe on WhatsApp.
// Shown only while the clinic's WhatsApp is connected.
export default function WhatsAppButton({ className = "btn wa", label = "Chat on WhatsApp" }) {
  const [link, setLink] = useState(null);
  useEffect(() => { api("/api/whatsapp/link", { auth: false }).then((r) => setLink(r.available ? r.link : null)).catch(() => {}); }, []);
  if (!link) return null;
  return <a className={className} href={link} target="_blank" rel="noopener noreferrer">{label}</a>;
}
