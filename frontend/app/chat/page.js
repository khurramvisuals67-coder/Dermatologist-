"use client";
import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import WhatsAppButton from "../../components/WhatsAppButton";
import { api } from "../../lib/api";

const GREETING = "Assalam o Alaikum! Welcome. How can I help you today?";
const START_CHIPS = [
  { label: "Treatments & prices", value: "menu:root" },
  { label: "Book an appointment", value: "I want to book an appointment" },
];
const POLL_MS = 3000;

const dayLabel = (iso) => new Date(iso + "T00:00:00").toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "short" });
const tm = (hhmm) => { const [h, m] = hhmm.split(":").map(Number); return `${(h % 12) || 12}:${String(m).padStart(2, "0")} ${h < 12 ? "AM" : "PM"}`; };

// The secret token lives only in this browser tab (sessionStorage) and is sent as a header; it is never in a URL.
function load() { try { return JSON.parse(sessionStorage.getItem("cf_session") || "null"); } catch { return null; } }
function save(v) { try { v ? sessionStorage.setItem("cf_session", JSON.stringify(v)) : sessionStorage.removeItem("cf_session"); } catch {} }

export default function Chat() {
  const [sess, setSess] = useState(null);                 // { id, token }
  const [msgs, setMsgs] = useState([{ role: "bot", text: GREETING, extras: { quick_replies: START_CHIPS } }]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [verified, setVerified] = useState(false);
  const [waiting, setWaiting] = useState(false);          // the AI is not answering: a team member will reply here
  const [ident, setIdent] = useState(false);
  const bottom = useRef(null);
  const lastSeq = useRef(0);
  const busyRef = useRef(false);
  const hdr = sess ? { "X-Session-Token": sess.token } : {};

  useEffect(() => {
    (async () => {
      try {
        const saved = load();
        if (saved) {
          const h = await api(`/api/chat/sessions/${saved.id}/messages`, { auth: false, headers: { "X-Session-Token": saved.token } }).catch(() => null);
          if (h) {
            setSess(saved);
            if (h.length) { lastSeq.current = h[h.length - 1].seq; setMsgs(h.map((m) => ({ role: m.role === "user" ? "user" : "bot", text: m.content, staff: m.role === "staff", sender: m.sender }))); }
            return;
          }
        }
        const s = await api("/api/chat/sessions", { method: "POST", auth: false });
        const v = { id: s.session_id, token: s.token };
        save(v); setSess(v);
      } catch (e) { setError(e.message); }
    })();
  }, []);
  useEffect(() => { bottom.current?.scrollIntoView({ behavior: "smooth", block: "end" }); }, [msgs, busy]);

  // The clinic's decision (approved / cancelled / rescheduled) arrives here without the patient typing anything.
  useEffect(() => {
    if (!sess) return;
    const t = setInterval(async () => {
      if (busyRef.current || document.hidden) return;
      try {
        const n = await api(`/api/chat/sessions/${sess.id}/messages?after_seq=${lastSeq.current}`, { auth: false, headers: { "X-Session-Token": sess.token } });
        if (busyRef.current || !n.length) return;
        lastSeq.current = n[n.length - 1].seq;
        const upd = n.filter((m) => (m.role === "assistant" && m.intent === "appointment_update") || m.role === "staff");
        if (upd.length) { setMsgs((m) => [...m, ...upd.map((u) => ({ role: "bot", text: u.content, notice: u.role !== "staff", staff: u.role === "staff", sender: u.sender }))]); setWaiting(false); }
      } catch {}
    }, POLL_MS);
    return () => clearInterval(t);
  }, [sess]);

  async function syncSeq() {            // after our own send, move the cursor past what we already show
    try {
      const n = await api(`/api/chat/sessions/${sess.id}/messages?after_seq=${lastSeq.current}`, { auth: false, headers: hdr });
      if (n.length) lastSeq.current = n[n.length - 1].seq;
    } catch {}
  }

  async function send(text, shown) {
    const t = (text ?? input).trim();
    if (!t || busy || !sess) return;
    setInput(""); setError(""); setBusy(true); busyRef.current = true;
    setMsgs((m) => [...m.map((x) => ({ ...x, extras: x.extras && { ...x.extras, used: true } })), { role: "user", text: shown || t }]);
    try {
      const r = await api("/api/chat/message", { method: "POST", body: { session_id: sess.id, message: t }, auth: false, headers: hdr });
      if (r.reply) { setMsgs((m) => [...m, { role: "bot", text: r.reply, extras: r }]); setWaiting(false); }
      else setWaiting(true);                      // held for the clinic team: the message was saved, nothing is generated
      if (r.verified) setVerified(true);
      await syncSeq();
    } catch (e) { setError(e.message); }
    busyRef.current = false; setBusy(false);
  }

  function formDone(reply) {
    setMsgs((m) => [...m.map((x) => ({ ...x, extras: x.extras && { ...x.extras, used: true } })), { role: "bot", text: reply }]);
    syncSeq();
  }

  function newChat() { save(null); location.reload(); }

  return (
    <div className="chat-page">
      <div className="chat-box">
        <div className="chat-head">
          <div><h1>Dr. Sidra Arif</h1><small>Aesthetic Physician · Jhelum · Virtual assistant (test build)</small></div>
          <div className="row"><button className="btn sm" onClick={() => setIdent((v) => !v)} title="Demo: WhatsApp will do this automatically">My number</button><WhatsAppButton className="btn wa sm" label="WhatsApp" /><button className="btn sm" onClick={newChat}>New chat</button><Link className="btn sm" href="/">Home</Link></div>
        </div>
        {ident && sess && <IdentifyBar sess={sess} onDone={() => setIdent(false)} />}
        <div className="msgs">
          {msgs.map((m, i) => <Message key={i} m={m} last={i === msgs.length - 1} send={send} busy={busy} sess={sess} verified={verified} setVerified={setVerified} formDone={formDone} />)}
          {waiting && !busy && <div className="msg notice tiny">Your message has reached the clinic team. A team member will reply here shortly.</div>}
          {busy && <div className="msg bot"><span className="typing"><i /><i /><i /></span></div>}
          {error && <div className="alert err">{error}</div>}
          <div ref={bottom} />
        </div>
        <form className="composer" onSubmit={(e) => { e.preventDefault(); send(); }}>
          <input value={input} onChange={(e) => setInput(e.target.value)} placeholder="Type your message... / پیغام لکھیں" maxLength={1000} disabled={!sess} aria-label="Message" />
          <button className="btn primary" disabled={busy || !input.trim() || !sess}>Send</button>
        </form>
      </div>
    </div>
  );
}

function Message({ m, last, send, busy, sess, verified, setVerified, formDone }) {
  const x = m.extras || {};
  const live = last && !x.used;
  return (
    <>
      <div className={`msg ${m.role} ${m.notice ? "notice" : ""} ${m.staff ? "staff" : ""}`}>{m.staff && <div className="tiny staff-h">{m.sender ? `${m.sender} · Clinic team` : "Clinic team"}</div>}{m.text}</div>
      {x.cards?.length > 0 && (
        <div className="cards">
          {x.cards.map((c, i) => (
            <div className="pcard" key={i}>
              <h3>{c.treatment}</h3>
              {c.items.map((it, j) => <div className="pr" key={j}><span>{it.variant || "Price"}</span><b>{it.price}</b></div>)}
            </div>
          ))}
        </div>
      )}
      {x.form?.type === "booking" && (live ? <BookingForm sess={sess} prefill={x.form.prefill} onDone={formDone} /> : <div className="tiny muted">Booking form closed.</div>)}
      {x.quick_replies?.length > 0 && (
        <div className="chips">{x.quick_replies.map((q) => <button key={q.value} className="chip" disabled={!live || busy} onClick={() => send(q.value, q.label)}>{q.label}</button>)}</div>
      )}
      {x.needs_verification && live && !verified && <VerifyBox sess={sess} onDone={() => { setVerified(true); send("show my appointments", "My appointments"); }} />}
    </>
  );
}

/** ONE form replaces the old name -> phone -> concern -> date -> time -> note conversation (zero LLM calls). */
function BookingForm({ sess, prefill, onDone }) {
  const [name, setName] = useState(prefill.name || "");
  const [phone, setPhone] = useState(prefill.phone || "");
  const [concern, setConcern] = useState(prefill.concern || "");
  const [note, setNote] = useState("");
  const [cal, setCal] = useState(null);
  const [day, setDay] = useState("");
  const [slots, setSlots] = useState(null);
  const [slot, setSlot] = useState(null);
  const [err, setErr] = useState("");
  const [b, setB] = useState(false);
  const hdr = { "X-Session-Token": sess.token };

  useEffect(() => {
    const q = prefill.treatment_id ? `?treatment_id=${prefill.treatment_id}` : "";
    api(`/api/public/calendar${q}`, { auth: false }).then((r) => {
      const all = Object.keys(r.days).sort(), d = r.dates;
      setCal(all.length ? { min: new Date().toISOString().slice(0, 10), max: all[all.length - 1], open_dates: d, full_dates: all.filter((k) => r.days[k] === "full") } : { empty: true });
      if (d.length) pickDay(d[0]);
    }).catch((e) => setErr(e.message));
  }, []); // eslint-disable-line

  async function pickDay(d) {
    setDay(d); setSlot(null); setSlots(null); setErr("");
    try {
      const q = prefill.treatment_id ? `&treatment_id=${prefill.treatment_id}` : "";
      setSlots((await api(`/api/public/slots?day=${d}${q}`, { auth: false })).all);
    } catch (e) { setErr(e.message); setSlots([]); }
  }

  const phoneOk = phone.replace(/\D/g, "").length >= 10;
  const ready = name.trim().length >= 2 && phoneOk && slot && !b;

  async function submit(e) {
    e.preventDefault(); setErr(""); setB(true);
    try {
      const r = await api("/api/chat/book", { method: "POST", auth: false, headers: hdr, body: {
        session_id: sess.id, name: name.trim(), phone: phone.trim(), concern: concern.trim() || null, treatment_id: prefill.treatment_id || null,
        doctor_id: slot.doctor_id, date: day, start: slot.start, note: note.trim() || null } });
      onDone(r.reply);
    } catch (e2) { setErr(e2.message); if (/taken|time/i.test(e2.message)) pickDay(day); }
    setB(false);
  }

  return (
    <form className="bform" onSubmit={submit}>
      <b>Book an appointment</b>
      <label>Full name<input value={name} onChange={(e) => setName(e.target.value)} disabled={prefill.locked} maxLength={80} required /></label>
      <label>Phone / WhatsApp<input value={phone} onChange={(e) => setPhone(e.target.value)} disabled={prefill.locked} inputMode="tel" placeholder="03XX XXXXXXX" required />
        {phone && !phoneOk && <span className="tiny err-t">Please enter a full phone number.</span>}</label>
      <label>What would you like help with?<input value={concern} onChange={(e) => setConcern(e.target.value)} maxLength={300} placeholder="e.g. acne scars, hair removal" /></label>
      <div className="lbl">Choose a date</div>
      {!cal && <div className="tiny muted">Loading calendar…</div>}
      {cal?.empty && <div className="tiny muted">No open dates are available right now. Please call the clinic.</div>}
      {cal && !cal.empty && <Calendar cal={cal} selected={day} busy={b} onPick={pickDay} />}
      {day && <div className="lbl">Times on {dayLabel(day)}</div>}
      {slots === null && day && <div className="tiny muted">Loading times…</div>}
      {slots && slots.length === 0 && <div className="tiny muted">No times on this day. Please pick another date.</div>}
      {slots && slots.length > 0 && !slots.some((s) => !s.booked) && <div className="tiny err-t">Fully booked on this day. Please pick another date.</div>}
      {slots && slots.length > 0 && (
        <div className="chips">{slots.map((s) => (
          <button type="button" key={s.doctor_id + s.start} disabled={s.booked} title={s.booked ? "Already booked" : undefined}
            className={`chip ${s.booked ? "booked" : ""} ${slot === s ? "sel" : ""}`} onClick={() => setSlot(s)}>{tm(s.start)}</button>))}</div>
      )}
      {slots && slots.some((s) => s.booked) && <div className="tiny muted"><span className="legend booked" /> Red times are already booked.</div>}
      <label>Note for the doctor (optional)<input value={note} onChange={(e) => setNote(e.target.value)} maxLength={500} /></label>
      {err && <div className="alert err" style={{ margin: 0 }}>{err}</div>}
      <button className="btn primary" disabled={!ready}>{b ? "Booking…" : "Book appointment"}</button>
      <div className="tiny muted">Your appointment is booked straight away and confirmed in this chat.</div>
    </form>
  );
}

/** DEMO: tells the clinic which number is writing (WhatsApp provides this automatically). Registered patients are handled by staff. */
function IdentifyBar({ sess, onDone }) {
  const [phone, setPhone] = useState(""); const [err, setErr] = useState(""); const [ok, setOk] = useState("");
  async function go(e) {
    e.preventDefault(); setErr(""); setOk("");
    try {
      const r = await api("/api/chat/identify", { method: "POST", auth: false, headers: { "X-Session-Token": sess.token }, body: { session_id: sess.id, phone } });
      setOk(r.registered ? "Registered patient: the clinic team will answer your messages." : "Thank you. The assistant will keep helping you.");
      setTimeout(onDone, 1800);
    } catch (e2) { setErr(e2.message); }
  }
  return (
    <form className="verify" onSubmit={go} style={{ margin: "8px 14px" }}>
      <b>Your phone number</b>
      <div className="tiny muted">Demo only. On WhatsApp the clinic already knows your number.</div>
      <div className="row"><input placeholder="03XX XXXXXXX" value={phone} onChange={(e) => setPhone(e.target.value)} inputMode="tel" /><button className="btn primary sm" disabled={!phone}>Save</button></div>
      {err && <div className="alert err" style={{ marginTop: 8, marginBottom: 0 }}>{err}</div>}
      {ok && <div className="alert ok" style={{ marginTop: 8, marginBottom: 0 }}>{ok}</div>}
    </form>
  );
}

function VerifyBox({ sess, onDone }) {
  const [phone, setPhone] = useState(""); const [code, setCode] = useState(""); const [err, setErr] = useState(""); const [b, setB] = useState(false);
  async function go(e) {
    e.preventDefault(); setErr(""); setB(true);
    try { await api("/api/chat/verify", { method: "POST", body: { session_id: sess.id, phone, code }, auth: false, headers: { "X-Session-Token": sess.token } }); onDone(); }
    catch (e2) { setErr(e2.message); }
    setB(false);
  }
  return (
    <form className="verify" onSubmit={go}>
      <b>Verify your identity</b>
      <div className="tiny muted">TEST MODE: enter the phone number registered with the clinic and the test code (default 123456). A real SMS/WhatsApp code is not part of this prototype.</div>
      <div className="row">
        <input placeholder="03XX XXXXXXX" value={phone} onChange={(e) => setPhone(e.target.value)} inputMode="tel" />
        <input placeholder="Test code" value={code} onChange={(e) => setCode(e.target.value)} style={{ maxWidth: 110 }} />
        <button className="btn primary sm" disabled={b || !phone || !code}>Verify</button>
      </div>
      {err && <div className="alert err" style={{ marginTop: 8, marginBottom: 0 }}>{err}</div>}
    </form>
  );
}

const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const iso2 = (y, m, d) => `${y}-${String(m + 1).padStart(2, "0")}-${String(d).padStart(2, "0")}`;

/** Month calendar: days the clinic is open are tappable, everything else is greyed out. */
function Calendar({ cal, onPick, busy, selected }) {
  const min = new Date(cal.min + "T00:00:00"), max = new Date(cal.max + "T00:00:00");
  const [ym, setYm] = useState({ y: min.getFullYear(), m: min.getMonth() });
  const open = new Set(cal.open_dates);
  const full = new Set(cal.full_dates || []);
  const first = new Date(ym.y, ym.m, 1);
  const lead = (first.getDay() + 6) % 7;                      // week starts Monday
  const days = new Date(ym.y, ym.m + 1, 0).getDate();
  const cells = [...Array(lead).fill(null), ...Array.from({ length: days }, (_, i) => i + 1)];
  const canPrev = new Date(ym.y, ym.m, 1) > new Date(min.getFullYear(), min.getMonth(), 1);
  const canNext = new Date(ym.y, ym.m + 1, 1) <= max;
  const go = (n) => setYm(({ y, m }) => { const d = new Date(y, m + n, 1); return { y: d.getFullYear(), m: d.getMonth() }; });
  return (
    <div className="cal">
      <div className="cal-head">
        <button type="button" className="cal-nav" disabled={!canPrev} onClick={() => go(-1)} aria-label="Previous month">‹</button>
        <b>{MONTHS[ym.m]} {ym.y}</b>
        <button type="button" className="cal-nav" disabled={!canNext} onClick={() => go(1)} aria-label="Next month">›</button>
      </div>
      <div className="cal-grid">
        {["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"].map((d) => <div key={d} className="cal-dow">{d}</div>)}
        {cells.map((d, i) => {
          if (!d) return <div key={i} />;
          const key = iso2(ym.y, ym.m, d);
          const ok = open.has(key), isFull = full.has(key);
          return <button type="button" key={i} disabled={!(ok || isFull) || busy} title={isFull ? "Fully booked" : undefined}
            className={`cal-day ${ok ? "ok" : ""} ${isFull ? "full" : ""} ${key === cal.min ? "today" : ""} ${key === selected ? "picked" : ""}`} onClick={() => onPick(key)}>{d}</button>;
        })}
      </div>
      <div className="tiny muted" style={{ marginTop: 6 }}>Green days have free times. {full.size > 0 && <><span className="legend booked" /> Red days are fully booked.</>}</div>
    </div>
  );
}
