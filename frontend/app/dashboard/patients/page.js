"use client";
import { useState } from "react";
import Link from "next/link";
import { api, fmtDate } from "../../../lib/api";
import { Field, Modal, Msg, Page, Pill, useLoad } from "../../../components/ui";

export default function Patients() {
  const [q, setQ] = useState(""); const [add, setAdd] = useState(false);
  const { data, error, loading, reload } = useLoad(() => api(`/api/patients?q=${encodeURIComponent(q)}`), [q]);
  return (
    <Page title="Patients" error={error} loading={loading} actions={<button className="btn primary" onClick={() => setAdd(true)}>+ Add patient</button>}>
      <div className="card">
        <div className="filters"><div className="grow"><label>Search name or phone</label><input style={{ width: "100%" }} value={q} onChange={(e) => setQ(e.target.value)} /></div></div>
        <div className="tablewrap"><table><thead><tr><th>Name</th><th>Phone</th><th>Type</th><th>Appointments</th><th>Active plans</th><th>Added</th></tr></thead>
          <tbody>{(data || []).map((p) => (
            <tr key={p.id}><td><Link href={`/dashboard/patients/${p.id}`}><b>{p.full_name}</b></Link></td><td>{p.phone}</td><td><Pill v={p.patient_type === "new" ? "requested" : "confirmed"}>{p.patient_type}</Pill></td><td>{p.appointment_count}</td><td>{p.active_plans}</td><td>{fmtDate(p.created_at.slice(0, 10))}</td></tr>))}</tbody></table>
          {data && data.length === 0 && <div className="empty">No patients found.</div>}</div>
      </div>
      {add && <AddPatient onClose={() => setAdd(false)} onDone={() => { setAdd(false); reload(); }} />}
    </Page>
  );
}
function AddPatient({ onClose, onDone }) {
  const [f, setF] = useState({ full_name: "", phone: "", patient_type: "new", notes: "" }); const [err, setErr] = useState("");
  async function go() { try { await api("/api/patients", { method: "POST", body: f }); onDone(); } catch (e) { setErr(e.message); } }
  return (<Modal title="Add patient" onClose={onClose}><Msg m={err && { text: err }} />
    <Field label="Full name"><input value={f.full_name} onChange={(e) => setF({ ...f, full_name: e.target.value })} /></Field>
    <Field label="Phone"><input value={f.phone} onChange={(e) => setF({ ...f, phone: e.target.value })} placeholder="03XX XXXXXXX" /></Field>
    <Field label="Type"><select value={f.patient_type} onChange={(e) => setF({ ...f, patient_type: e.target.value })}><option value="new">New</option><option value="existing">Existing</option></select></Field>
    <Field label="Staff notes (private)"><textarea rows={3} value={f.notes} onChange={(e) => setF({ ...f, notes: e.target.value })} /></Field>
    <div className="row"><button className="btn primary" disabled={!f.full_name || !f.phone} onClick={go}>Save</button><button className="btn" onClick={onClose}>Cancel</button></div></Modal>);
}
