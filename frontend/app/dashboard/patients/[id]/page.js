"use client";
import { useState } from "react";
import { useParams } from "next/navigation";
import Link from "next/link";
import { api, fmtDate, fmtTime } from "../../../../lib/api";
import { Msg, Page, Pill, useLoad } from "../../../../components/ui";
import { PlanCard } from "../../../../components/PlanCard";

export default function PatientDetail() {
  const { id } = useParams();
  const { data: p, error, loading, reload } = useLoad(() => api(`/api/patients/${id}`), [id]);
  const [notes, setNotes] = useState(null); const [msg, setMsg] = useState(null);
  async function saveNotes() { try { await api(`/api/patients/${id}`, { method: "PATCH", body: { notes } }); setMsg({ type: "ok", text: "Notes saved." }); reload(); } catch (e) { setMsg({ text: e.message }); } }
  return (
    <Page title={p?.full_name || "Patient"} sub={p && `${p.phone} · ${p.patient_type} patient`} error={error} loading={loading} actions={<Link className="btn" href="/dashboard/patients">← All patients</Link>}>
      <Msg m={msg} />
      {p && (<div className="grid g2">
        <div className="card"><h2>Appointment history</h2>
          {p.appointments.length === 0 ? <div className="empty">No appointments.</div> :
            <table><tbody>{p.appointments.map((a) => (<tr key={a.id}><td>{fmtDate(a.appointment_date)}<div className="tiny muted">{fmtTime(a.start_time)}</div></td><td>{a.treatment_name || a.patient_concern || "-"}</td><td className="right"><Pill v={a.status} /></td></tr>))}</tbody></table>}
          {p.main_concerns.length > 0 && <p className="tiny muted">Concerns raised: {p.main_concerns.join(" · ")}</p>}
        </div>
        <div className="card"><h2>Staff notes <span className="pill test">staff only</span></h2>
          <textarea rows={6} style={{ width: "100%" }} value={notes ?? p.notes ?? ""} onChange={(e) => setNotes(e.target.value)} />
          <p style={{ marginBottom: 0 }}><button className="btn primary" disabled={notes === null} onClick={saveNotes}>Save notes</button></p>
        </div>
        <div style={{ gridColumn: "1 / -1" }} className="card"><h2>Treatment plans</h2>
          {p.treatment_plans.length === 0 ? <div className="empty">No treatment plans. Create one from the Treatment plans page.</div> :
            <div className="grid g2">{p.treatment_plans.map((pl) => <PlanCard key={pl.id} plan={pl} onChange={reload} />)}</div>}
        </div>
      </div>)}
    </Page>
  );
}
