"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { api, fmtDateTime } from "../../../lib/api";
import { Msg, Page } from "../../../components/ui";
import WhatsAppHealth from "../../../components/WhatsAppHealth";

const MODES = [
  { v: "ai_auto", label: "AI Automatic", hint: "The AI answers every message." },
  { v: "human_only", label: "Human Only", hint: "The AI never answers. Staff reply by hand." },
  { v: "ai_paused", label: "AI Paused", hint: "The AI is silent for now. Staff handle the chat." },
  { v: "shared", label: "Shared AI + Human", hint: "The AI answers and staff can write too. The AI stays quiet once staff have replied." },
];
const VIEWS = [["all", "All"], ["needs_reply", "Needs reply"], ["unread", "Unread"], ["mine", "Mine"], ["unassigned", "Unassigned"]];
const EVENT_TEXT = {
  takeover: (e) => `${e.actor} took over the conversation (AI paused)`,
  returned_to_ai: (e) => `${e.actor} returned the conversation to the AI`,
  mode_changed: (e) => `${e.actor} set the mode to ${modeLabel(e.detail?.to)}${e.detail?.paused_minutes ? ` for ${e.detail.paused_minutes} min` : ""}`,
  mode_default: (e) => `Mode set to ${modeLabel(e.detail?.to)} (${e.detail?.reason})`,
  assigned: (e) => (e.detail?.to ? `${e.actor} assigned it to ${e.detail.to}` : `${e.actor} removed the assignment`),
};
const modeLabel = (v) => MODES.find((m) => m.v === v)?.label || v;
const ago = (d) => {
  if (!d) return ""; const s = Math.max(0, (Date.now() - new Date(d).getTime()) / 1000);
  if (s < 60) return "now"; if (s < 3600) return `${Math.floor(s / 60)}m`; if (s < 86400) return `${Math.floor(s / 3600)}h`; return `${Math.floor(s / 86400)}d`;
};
const who = (c) => c.contact_name || c.patient_name || c.contact_phone || `Visitor ${String(c.id).slice(0, 4)}`;

export default function Inbox() {
  const [view, setView] = useState("all"); const [q, setQ] = useState("");
  const [list, setList] = useState(null); const [sel, setSel] = useState(null);
  const [staff, setStaff] = useState([]); const [actor, setActor] = useState("");
  const [ai, setAi] = useState(true); const [msg, setMsg] = useState(null); const [err, setErr] = useState("");

  useEffect(() => { try { setActor(localStorage.getItem("cf_actor") || ""); } catch {} }, []);
  const loadStaff = useCallback(() => api("/api/staff-members").then(setStaff).catch(() => {}), []);
  useEffect(() => { loadStaff(); }, [loadStaff]);
  const pickActor = (v) => { setActor(v); try { localStorage.setItem("cf_actor", v); } catch {} };

  const loadList = useCallback(async () => {
    try {
      const [l, s] = await Promise.all([api(`/api/inbox?view=${view}&q=${encodeURIComponent(q)}&me=${encodeURIComponent(actor)}`), api("/api/ai")]);
      setList(l); setAi(s.enabled); setErr("");
    } catch (e) { setErr(e.message); }
  }, [view, q, actor]);
  useEffect(() => { loadList(); const t = setInterval(loadList, 5000); return () => clearInterval(t); }, [loadList]);

  async function toggleAi() {
    try { const r = await api("/api/ai", { method: "PUT", body: { enabled: !ai } }); setAi(r.enabled); setMsg({ type: r.enabled ? "ok" : "warn", text: r.enabled ? "AI is ON. Conversations answer according to their own mode." : "AI is OFF for every conversation. Each conversation keeps its own mode." }); loadList(); }
    catch (e) { setMsg({ text: e.message }); }
  }

  return (
    <Page title="Inbox" sub="Every patient chat. Reply, take over, hand back to the AI, or assign. Messages and settings are saved in the database." error={err}
      actions={<>
        <label className="row tiny muted">I am&nbsp;
          <select value={actor} onChange={(e) => pickActor(e.target.value)}><option value="">(login name)</option>{staff.map((s) => <option key={s.id}>{s.name}</option>)}</select></label>
        <AddStaff onAdded={loadStaff} />
        <button className={`btn ai-switch ${ai ? "on" : "off"}`} onClick={toggleAi} title="Pauses all AI answers without changing any conversation's mode">AI {ai ? "ON" : "OFF"}</button>
      </>}>
      <Msg m={msg} />
      <WhatsAppHealth />
      {!ai && <div className="alert warn">The AI is switched <b>OFF</b> globally: it answers nobody. Patient messages still arrive here. Conversation modes are unchanged and apply again when you switch it back on.</div>}
      <div className="inbox">
        <div className="card inbox-list">
          <input placeholder="Search name, phone, message..." value={q} onChange={(e) => setQ(e.target.value)} />
          <div className="tabs sm">{VIEWS.map(([v, l]) => <button key={v} className={view === v ? "on" : ""} onClick={() => setView(v)}>{l}</button>)}</div>
          {list && list.length === 0 && <div className="empty">No conversations here yet. Open the patient chat and send a message.</div>}
          {(list || []).map((c) => (
            <button key={c.id} className={`conv ${sel === c.id ? "on" : ""}`} onClick={() => setSel(c.id)}>
              <div className="row"><b className="grow">{who(c)}</b>{c.unread > 0 && <span className="badge">{c.unread}</span>}<span className="tiny muted">{ago(c.last_message_at)}</span></div>
              <div className="tiny muted clip">{c.last_role === "user" ? "" : c.last_role === "staff" ? "You: " : "AI: "}{c.last_text}</div>
              <div className="row" style={{ gap: 6, marginTop: 4 }}>
                <span className={`pill ${c.mode}`}>{c.mode_label}</span>
                {c.needs_staff && <span className="pill high">Needs reply</span>}
                {c.assigned_to && <span className="tiny muted">→ {c.assigned_to}</span>}
                {c.is_registered && <span className="tiny muted">Patient</span>}
                {c.is_whatsapp && <span className="pill wa">WhatsApp</span>}
              </div>
            </button>))}
        </div>
        <div className="inbox-thread">
          {sel ? <Thread key={sel} sid={sel} staff={staff} actor={actor} onChanged={loadList} /> : <div className="card empty">Select a conversation.</div>}
        </div>
      </div>
    </Page>
  );
}

function AddStaff({ onAdded }) {
  const [open, setOpen] = useState(false); const [name, setName] = useState("");
  async function add(e) { e.preventDefault(); try { await api("/api/staff-members", { method: "POST", body: { name } }); setName(""); setOpen(false); onAdded(); } catch {} }
  return open ? <form className="row" onSubmit={add}><input value={name} onChange={(e) => setName(e.target.value)} placeholder="Staff name" maxLength={40} autoFocus /><button className="btn sm primary" disabled={name.trim().length < 2}>Add</button></form>
    : <button className="btn sm" onClick={() => setOpen(true)}>+ Staff member</button>;
}

function Thread({ sid, staff, actor, onChanged }) {
  const [conv, setConv] = useState(null); const [items, setItems] = useState([]); const [text, setText] = useState("");
  const [msg, setMsg] = useState(null); const [busy, setBusy] = useState(false); const [mins, setMins] = useState("");
  const last = useRef(0); const bottom = useRef(null); const events = useRef([]); const [failed, setFailed] = useState([]);

  const pull = useCallback(async (first) => {
    try {
      const r = await api(`/api/inbox/${sid}/messages?after_seq=${first ? 0 : last.current}`);
      setConv(r.conversation); events.current = r.events; setFailed(r.failed_deliveries || []);
      if (first) { setItems(r.messages); } else if (r.messages.length) { setItems((p) => [...p, ...r.messages.filter((m) => !p.some((x) => x.seq === m.seq))]); }
      if (r.messages.length) last.current = r.messages[r.messages.length - 1].seq;
      if (r.conversation.unread > 0) { await api(`/api/inbox/${sid}/read`, { method: "POST" }); onChanged(); }
    } catch (e) { setMsg({ text: e.message }); }
  }, [sid, onChanged]);
  useEffect(() => { pull(true); const t = setInterval(() => pull(false), 3000); return () => clearInterval(t); }, [pull]);
  useEffect(() => { bottom.current?.scrollIntoView({ block: "end" }); }, [items.length]);

  const act = async (path, body) => {
    setBusy(true); setMsg(null);
    try { const r = await api(`/api/inbox/${sid}/${path}`, { method: "POST", body: { actor: actor || null, ...body } }); await pull(false); onChanged(); return r; }
    catch (e) { setMsg({ text: e.message }); }
    finally { setBusy(false); }
  };
  async function send(e) {
    e.preventDefault(); const t = text.trim(); if (!t) return;
    setText(""); const r = await act("reply", { text: t });
    if (r?.mode_changed_to) setMsg({ type: "ok", text: "You replied, so the AI is paused for this conversation. Use “Return to AI” to hand it back." });
    pull(false);
  }
  if (!conv) return <div className="card empty">Loading...</div>;
  const timeline = [...items.map((m) => ({ t: m.created_at, m })), ...events.current.filter((e) => EVENT_TEXT[e.action]).map((e) => ({ t: e.created_at, e }))]
    .sort((a, b) => new Date(a.t) - new Date(b.t));

  return (
    <div className="card thread">
      <div className="row" style={{ alignItems: "flex-start" }}>
        <div className="grow">
          <h2 style={{ margin: 0 }}>{who(conv)}</h2>
          <div className="tiny muted">
            {conv.is_whatsapp && <span className="pill wa" style={{ marginRight: 6 }}>WhatsApp</span>}{conv.contact_phone || "Phone not given"}{conv.is_registered && " · registered patient"}
            {conv.patient_id && <> · <Link href={`/dashboard/patients/${conv.patient_id}`}>Open patient record</Link></>}
          </div>
        </div>
        <button className={`btn ai-switch ${conv.mode === "ai_auto" || conv.mode === "shared" ? "on" : "off"}`} disabled={busy}
          title="Turn the AI on or off for THIS conversation only (the AI button at the top is for all conversations)"
          onClick={() => conv.mode === "ai_auto" || conv.mode === "shared" ? act("mode", { mode: "ai_paused", paused_minutes: null }) : act("return-to-ai", {})}>
          AI {conv.mode === "ai_auto" || conv.mode === "shared" ? "ON" : "OFF"} for this chat</button>
        <span className={`pill ${conv.mode}`}>{conv.mode_label}</span>
      </div>
      <div className={`alert ${conv.ai_will_reply ? "ok" : "warn"}`} style={{ margin: "10px 0" }}>
        {conv.ai_will_reply ? "The AI will answer the next patient message." : "The AI will NOT answer the next patient message. A staff member must reply."}
        {conv.mode === "ai_paused" && conv.paused_until && <> The AI resumes at {fmtDateTime(conv.paused_until)}.</>}
      </div>

      <div className="modes">
        {MODES.map((m) => (
          <button key={m.v} disabled={busy} className={`mode ${conv.mode === m.v ? "on" : ""}`} title={m.hint}
            onClick={() => act("mode", { mode: m.v, paused_minutes: m.v === "ai_paused" && mins ? Number(mins) : null })}>
            <b>{m.label}</b><span className="tiny">{m.hint}</span>
          </button>))}
      </div>
      <div className="row" style={{ margin: "10px 0" }}>
        {conv.mode !== "ai_auto" && <button className="btn sm primary" disabled={busy} onClick={() => act("return-to-ai", {})}>Return to AI</button>}
        {conv.mode === "ai_auto" || conv.mode === "shared" ? <button className="btn sm" disabled={busy} onClick={() => act("takeover", {})}>Take over (pause AI)</button> : null}
        <label className="row tiny muted">Pause for&nbsp;
          <select value={mins} onChange={(e) => setMins(e.target.value)}><option value="">until I resume it</option><option value="15">15 min</option><option value="30">30 min</option><option value="60">1 hour</option><option value="240">4 hours</option></select>
          <span>(used with “AI Paused”)</span></label>
        <span className="grow" />
        <label className="row tiny muted">Assigned to&nbsp;
          <select value={conv.assigned_to || ""} disabled={busy} onChange={(e) => act("assign", { assignee: e.target.value || null })}>
            <option value="">Nobody</option>{staff.map((s) => <option key={s.id}>{s.name}</option>)}</select></label>
      </div>
      <Msg m={msg} />
      {failed.length > 0 && <div className="alert err">A message to this patient was not delivered on WhatsApp: {failed[0].error}</div>}

      <div className="tmsgs">
        {timeline.map((x, i) => x.e ? <div key={"e" + i} className="ev">{EVENT_TEXT[x.e.action](x.e)} · {fmtDateTime(x.e.created_at)}</div> : (
          <div key={x.m.seq} className={`bub ${x.m.role}`}>
            <div className="tiny bub-h">{x.m.role === "user" ? who(conv) : x.m.role === "staff" ? (x.m.sender || "Staff") : "AI"} · {fmtDateTime(x.m.created_at)}</div>
            {x.m.content}
          </div>))}
        <div ref={bottom} />
      </div>
      <form className="composer" onSubmit={send}>
        <textarea value={text} onChange={(e) => setText(e.target.value)} rows={2} maxLength={2000} placeholder={`Reply to ${who(conv)} (the patient sees it in their chat)...`}
          onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) send(e); }} />
        <button className="btn primary" disabled={busy || !text.trim()}>Send</button>
      </form>
      {conv.mode === "ai_auto" && <div className="tiny muted">Sending a reply while the AI is automatic pauses the AI for this conversation.</div>}
    </div>
  );
}
