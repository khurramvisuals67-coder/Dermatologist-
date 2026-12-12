"use client";
import { useState } from "react";
import { api, fmtDate } from "../lib/api";
import { Field, Modal, Msg, Pill } from "./ui";

export function PlanCard({ plan, onChange, showPatient }) {
  const [open, setOpen] = useState(false);
  const pct = plan.planned_sessions ? Math.round((plan.completed_sessions / plan.planned_sessions) * 100) : null;
  return (
    <div className="card" style={{ padding: 14 }}>
      <div className="row"><div className="grow"><b>{plan.treatment_name}</b>{showPatient && <div className="muted tiny">{plan.patient_name} · {plan.patient_phone}</div>}</div>
        {plan.followup_state && <Pill v={plan.followup_state}>{plan.followup_state === "overdue" ? "Follow-up overdue" : "Follow-up due soon"}</Pill>}<Pill v={plan.status} /></div>
      <div className="tiny muted" style={{ margin: "6px 0" }}>Started {fmtDate(plan.start_date)}{plan.end_date ? ` · ends ${fmtDate(plan.end_date)}` : ""}{plan.frequency_description ? ` · ${plan.frequency_description}` : " · frequency not set by doctor"}</div>
      {plan.planned_sessions ? (<>
        <div className="bar"><i style={{ width: `${pct}%` }} /></div>
        <div className="tiny" style={{ margin: "4px 0 8px" }}><b>{plan.completed_sessions}</b> completed · <b>{plan.remaining_sessions}</b> remaining · {plan.planned_sessions} planned</div></>)
        : <div className="tiny muted" style={{ marginBottom: 8 }}>Total sessions not set. {plan.completed_sessions} completed.</div>}
      <div className="tiny">Next follow-up: <b>{plan.next_followup_date ? fmtDate(plan.next_followup_date) : "not set"}</b></div>
      {plan.doctor_instructions && <div className="tiny muted" style={{ marginTop: 4 }}>Doctor's instructions: {plan.doctor_instructions}</div>}
      <p style={{ marginBottom: 0 }}><button className="btn sm" onClick={() => setOpen(true)}>Sessions &amp; follow-up</button></p>
      {open && <SessionModal plan={plan} onClose={() => { setOpen(false); onChange?.(); }} />}
    </div>
  );
}

function SessionModal({ plan, onClose }) {
  const [cur, setCur] = useState(plan); const [sessions, setSessions] = useState(null); const [msg, setMsg] = useState(null);
  const [next, setNext] = useState(plan.next_followup_date || ""); const [status, setStatus] = useState(plan.status);
  async function load() { const d = await api(`/api/treatment-plans/${plan.id}`); setCur(d); setSessions(d.sessions); }
  if (sessions === null) load().catch((e) => setMsg({ text: e.message }));
  async function mark(n, st) {
    setMsg(null);
    try { const d = await api(`/api/treatment-plans/${plan.id}/sessions`, { method: "POST", body: { session_number: n, status: st } }); setCur(d); setSessions(d.sessions); }
    catch (e) { setMsg({ text: e.message }); }
  }
  async function saveMeta() {
    try { const d = await api(`/api/treatment-plans/${plan.id}`, { method: "PATCH", body: { next_followup_date: next || null, status } }); setCur({ ...cur, ...d }); setMsg({ type: "ok", text: "Saved." }); }
    catch (e) { setMsg({ text: e.message }); }
  }
  return (<Modal title={`${plan.treatment_name} · ${plan.patient_name || ""}`} onClose={onClose}><Msg m={msg} />
    <div className="tiny muted" style={{ marginBottom: 8 }}>Completed {cur.completed_sessions}{cur.planned_sessions ? ` of ${cur.planned_sessions} (${cur.remaining_sessions} remaining)` : ""}. Follow-up dates are only ever set by the doctor, never guessed.</div>
    <div className="tablewrap"><table><thead><tr><th>#</th><th>Status</th><th>Done on</th><th></th></tr></thead><tbody>
      {(sessions || []).map((s) => (<tr key={s.id}><td>{s.session_number}</td><td><Pill v={s.status === "planned" ? "needs_review" : s.status === "completed" ? "completed" : "cancelled"}>{s.status}</Pill></td><td>{s.completed_date ? fmtDate(s.completed_date) : "-"}</td>
        <td className="right"><div className="row" style={{ gap: 4, justifyContent: "flex-end" }}>{s.status !== "completed" && <button className="btn sm" onClick={() => mark(s.session_number, "completed")}>Mark done</button>}{s.status === "planned" && <button className="btn sm danger" onClick={() => mark(s.session_number, "missed")}>Missed</button>}{s.status !== "planned" && <button className="btn sm" onClick={() => mark(s.session_number, "planned")}>Reset</button>}</div></td></tr>))}
    </tbody></table></div>
    {sessions && sessions.length === 0 && <div className="empty">No planned sessions listed. Set the number of sessions when creating the plan.</div>}
    <div className="grid g2" style={{ marginTop: 12 }}>
      <Field label="Next follow-up date"><input type="date" value={next} onChange={(e) => setNext(e.target.value)} /></Field>
      <Field label="Plan status"><select value={status} onChange={(e) => setStatus(e.target.value)}>{["active", "paused", "completed", "cancelled"].map((s) => <option key={s}>{s}</option>)}</select></Field>
    </div>
    <div className="row"><button className="btn primary" onClick={saveMeta}>Save</button><button className="btn" onClick={onClose}>Close</button></div>
  </Modal>);
}
