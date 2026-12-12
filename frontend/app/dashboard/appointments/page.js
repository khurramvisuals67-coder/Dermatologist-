"use client";
import { useState } from "react";
import { api, fmtDate, fmtTime, iso, STATUS_LABEL } from "../../../lib/api";
import { Field, Modal, Msg, Page, Pill, useLoad } from "../../../components/ui";

const today = () => iso(new Date());
const plus = (n) => { const d = new Date(); d.setDate(d.getDate() + n); return iso(d); };

export default function Appointments() {
  const [f, setF] = useState({ date_from: plus(-7), date_to: plus(30), status: "", q: "" });
  const qs = new URLSearchParams(Object.entries(f).filter(([, v]) => v)).toString();
  const { data, error, loading, reload } = useLoad(() => api(`/api/appointments?${qs}`), [qs]);
  const [modal, setModal] = useState(null); const [msg, setMsg] = useState(null);

  async function act(a, status, reason) {
    setMsg(null);
    try { await api(`/api/appointments/${a.id}`, { method: "PATCH", body: { status, reason } }); setMsg({ type: "ok", text: `${a.patient_name}: ${STATUS_LABEL[status]}` }); reload(); }
    catch (e) { setMsg({ text: e.message }); }
  }
  return (
    <Page title="Appointments" error={error} loading={loading}
      actions={<button className="btn primary" onClick={() => setModal({ kind: "new" })}>+ New appointment</button>}>
      <Msg m={msg} />
      <div className="card">
        <div className="filters">
          <div><label>From</label><input type="date" value={f.date_from} onChange={(e) => setF({ ...f, date_from: e.target.value })} /></div>
          <div><label>To</label><input type="date" value={f.date_to} onChange={(e) => setF({ ...f, date_to: e.target.value })} /></div>
          <div><label>Status</label><select value={f.status} onChange={(e) => setF({ ...f, status: e.target.value })}><option value="">All</option>{Object.entries(STATUS_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></div>
          <div className="grow"><label>Search name / phone</label><input style={{ width: "100%" }} value={f.q} onChange={(e) => setF({ ...f, q: e.target.value })} /></div>
          <button className="btn" onClick={() => setF({ date_from: today(), date_to: today(), status: "", q: "" })}>Today</button>
        </div>
        <div className="tablewrap">
          <table><thead><tr><th>Date</th><th>Time</th><th>Patient</th><th>Concern / treatment</th><th>Status</th><th>Actions</th></tr></thead>
            <tbody>
              {(data || []).map((a) => (
                <tr key={a.id}>
                  <td>{fmtDate(a.appointment_date)}</td><td>{fmtTime(a.start_time)}</td>
                  <td><b>{a.patient_name}</b><div className="tiny muted">{a.patient_phone}</div></td>
                  <td>{a.treatment_name || a.patient_concern || "-"}{a.patient_note && <div className="tiny muted">Note: {a.patient_note}</div>}{a.cancel_reason && <div className="tiny muted">Reason: {a.cancel_reason}</div>}</td>
                  <td><Pill v={a.status} /></td>
                  <td><div className="row" style={{ gap: 6 }}>
                    {["requested", "pending_approval"].includes(a.status) && <button className="btn sm primary" onClick={() => act(a, "confirmed")}>Approve</button>}
                    {a.status === "confirmed" && <button className="btn sm" onClick={() => act(a, "completed")}>Complete</button>}
                    {["requested", "pending_approval", "confirmed"].includes(a.status) && <>
                      <button className="btn sm" onClick={() => setModal({ kind: "resched", a })}>Reschedule</button>
                      {a.status === "confirmed" && <button className="btn sm" onClick={() => act(a, "no_show")}>No-show</button>}
                      <button className="btn sm danger" onClick={() => setModal({ kind: "cancel", a })}>Cancel</button></>}
                  </div></td>
                </tr>))}
            </tbody></table>
          {data && data.length === 0 && <div className="empty">No appointments for these filters.</div>}
        </div>
      </div>
      {modal?.kind === "cancel" && <CancelModal a={modal.a} onClose={() => setModal(null)} onDone={(r) => { setModal(null); act(modal.a, "cancelled", r); }} />}
      {modal?.kind === "resched" && <ReschedModal a={modal.a} onClose={() => setModal(null)} onDone={() => { setModal(null); setMsg({ type: "ok", text: "Appointment rescheduled." }); reload(); }} />}
      {modal?.kind === "new" && <NewModal onClose={() => setModal(null)} onDone={() => { setModal(null); setMsg({ type: "ok", text: "Appointment created." }); reload(); }} />}
    </Page>
  );
}

function CancelModal({ a, onClose, onDone }) {
  const [r, setR] = useState("");
  return (<Modal title={`Cancel ${a.patient_name}'s appointment?`} onClose={onClose}>
    <Field label="Reason (optional)"><input value={r} onChange={(e) => setR(e.target.value)} maxLength={300} /></Field>
    <div className="row"><button className="btn danger" onClick={() => onDone(r)}>Cancel appointment</button><button className="btn" onClick={onClose}>Keep</button></div></Modal>);
}

function SlotPicker({ doctorId, treatmentId, value, onChange, date, setDate }) {
  const { data: slots, error } = useLoad(() => doctorId && date ? api(`/api/slots?doctor_id=${doctorId}&date=${date}${treatmentId ? `&treatment_id=${treatmentId}` : ""}`) : Promise.resolve([]), [doctorId, date, treatmentId]);
  return (<>
    <Field label="Date"><input type="date" min={today()} value={date} onChange={(e) => { setDate(e.target.value); onChange(null); }} /></Field>
    <Field label="Available slots">
      {error && <div className="alert err">{error}</div>}
      <div className="row" style={{ gap: 6 }}>{(slots || []).map((s) => <button type="button" key={s.start} className={`btn sm ${value?.start === s.start ? "primary" : ""}`} onClick={() => onChange(s)}>{fmtTime(s.start)}</button>)}</div>
      {slots && slots.length === 0 && <div className="tiny muted">No free slots on this day (closed, on leave, or fully booked).</div>}
    </Field></>);
}

function ReschedModal({ a, onClose, onDone }) {
  const [date, setDate] = useState(a.appointment_date); const [slot, setSlot] = useState(null); const [err, setErr] = useState("");
  async function go() { try { await api(`/api/appointments/${a.id}`, { method: "PATCH", body: { date, start: slot.start } }); onDone(); } catch (e) { setErr(e.message); } }
  return (<Modal title={`Reschedule ${a.patient_name}`} onClose={onClose}>
    <Msg m={err && { text: err }} />
    <SlotPicker doctorId={a.doctor_id} treatmentId={a.treatment_id} date={date} setDate={setDate} value={slot} onChange={setSlot} />
    <div className="row"><button className="btn primary" disabled={!slot} onClick={go}>Move appointment</button><button className="btn" onClick={onClose}>Close</button></div></Modal>);
}

function NewModal({ onClose, onDone }) {
  const { data: docs } = useLoad(() => api("/api/doctors")); const { data: pats } = useLoad(() => api("/api/patients?limit=500"));
  const [pid, setPid] = useState(""); const [name, setName] = useState(""); const [phone, setPhone] = useState(""); const [concern, setConcern] = useState("");
  const [date, setDate] = useState(plus(1)); const [slot, setSlot] = useState(null); const [err, setErr] = useState("");
  const doc = docs?.[0];
  async function go() {
    setErr("");
    try { await api("/api/appointments", { method: "POST", body: { patient_id: pid || null, full_name: name || null, phone: phone || null, doctor_id: doc.id, date, start: slot.start, concern: concern || null } }); onDone(); }
    catch (e) { setErr(e.message); }
  }
  return (<Modal title="New appointment" onClose={onClose}>
    <Msg m={err && { text: err }} />
    <Field label="Existing patient"><select value={pid} onChange={(e) => setPid(e.target.value)}><option value="">- new patient -</option>{(pats || []).map((p) => <option key={p.id} value={p.id}>{p.full_name} · {p.phone}</option>)}</select></Field>
    {!pid && <div className="grid g2"><Field label="Full name"><input value={name} onChange={(e) => setName(e.target.value)} /></Field><Field label="Phone"><input value={phone} onChange={(e) => setPhone(e.target.value)} placeholder="03XX XXXXXXX" /></Field></div>}
    <Field label="Concern (optional)"><input value={concern} onChange={(e) => setConcern(e.target.value)} maxLength={300} /></Field>
    {doc && <SlotPicker doctorId={doc.id} date={date} setDate={setDate} value={slot} onChange={setSlot} />}
    <div className="row"><button className="btn primary" disabled={!slot || (!pid && (!name || !phone))} onClick={go}>Create (confirmed)</button><button className="btn" onClick={onClose}>Close</button></div></Modal>);
}
