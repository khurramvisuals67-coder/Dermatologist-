"use client";
import { useState } from "react";
import { api, iso } from "../../../lib/api";
import { PlanCard } from "../../../components/PlanCard";
import { Field, Modal, Msg, Page, useLoad } from "../../../components/ui";

export default function Plans() {
  const [flt, setFlt] = useState("active");
  const { data, error, loading, reload } = useLoad(() => api(`/api/treatment-plans?${flt === "due" ? "followup=due&status=active" : flt ? `status=${flt}` : ""}`), [flt]);
  const [add, setAdd] = useState(false);
  return (
    <Page title="Treatment plans & follow-ups" sub="Multi-session and long-term plans. Dates and frequency are entered by the doctor." error={error} loading={loading}
      actions={<button className="btn primary" onClick={() => setAdd(true)}>+ New plan</button>}>
      <div className="tabs">{[["active", "Active"], ["due", "Follow-up due / overdue"], ["completed", "Completed"], ["", "All"]].map(([k, l]) => <button key={k} className={flt === k ? "on" : ""} onClick={() => setFlt(k)}>{l}</button>)}</div>
      <div className="grid g3">{(data || []).map((p) => <PlanCard key={p.id} plan={p} showPatient onChange={reload} />)}</div>
      {data && data.length === 0 && <div className="card empty">No plans here.</div>}
      {add && <NewPlan onClose={() => setAdd(false)} onDone={() => { setAdd(false); reload(); }} />}
    </Page>
  );
}
function NewPlan({ onClose, onDone }) {
  const { data: pats } = useLoad(() => api("/api/patients?limit=500")); const { data: treats } = useLoad(() => api("/api/treatments")); const { data: docs } = useLoad(() => api("/api/doctors"));
  const [f, setF] = useState({ patient_id: "", treatment_id: "", start_date: iso(new Date()), end_date: "", planned_sessions: "", frequency_description: "", next_followup_date: "", doctor_instructions: "" }); const [err, setErr] = useState("");
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });
  async function go() {
    const body = { ...f, doctor_id: docs?.[0]?.id || null, planned_sessions: f.planned_sessions ? +f.planned_sessions : null };
    Object.keys(body).forEach((k) => body[k] === "" && (body[k] = null));
    try { await api("/api/treatment-plans", { method: "POST", body }); onDone(); } catch (e) { setErr(e.message); }
  }
  return (<Modal title="New treatment plan" onClose={onClose}><Msg m={err && { text: err }} />
    <Field label="Patient"><select value={f.patient_id} onChange={set("patient_id")}><option value="">Select...</option>{(pats || []).map((p) => <option key={p.id} value={p.id}>{p.full_name} · {p.phone}</option>)}</select></Field>
    <Field label="Treatment"><select value={f.treatment_id} onChange={set("treatment_id")}><option value="">Select...</option>{(treats || []).map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}</select></Field>
    <div className="grid g2"><Field label="Start date"><input type="date" value={f.start_date} onChange={set("start_date")} /></Field><Field label="End date (optional)"><input type="date" value={f.end_date} onChange={set("end_date")} /></Field>
      <Field label="Planned sessions"><input type="number" min="1" value={f.planned_sessions} onChange={set("planned_sessions")} /></Field><Field label="Next follow-up"><input type="date" value={f.next_followup_date} onChange={set("next_followup_date")} /></Field></div>
    <Field label="Frequency (doctor's wording)"><input value={f.frequency_description} onChange={set("frequency_description")} placeholder="e.g. every 4 weeks" /></Field>
    <Field label="Doctor's instructions"><textarea rows={2} value={f.doctor_instructions} onChange={set("doctor_instructions")} /></Field>
    <div className="row"><button className="btn primary" disabled={!f.patient_id || !f.treatment_id} onClick={go}>Create plan</button><button className="btn" onClick={onClose}>Cancel</button></div></Modal>);
}
