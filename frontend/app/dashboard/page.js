"use client";
import Link from "next/link";
import { api, fmtTime, fmtDate, iso } from "../../lib/api";
import { Kpi, Page, Pill, useLoad } from "../../components/ui";

export default function Overview() {
  const { data: s, error, loading } = useLoad(() => api("/api/dashboard/summary"));
  const { data: n } = useLoad(() => api("/api/notifications?unread=true&limit=6"));
  return (
    <Page title="Overview" sub={s ? `Clinic date ${fmtDate(s.period.to)} · period figures cover the last 30 days` : ""} error={error} loading={loading}>
      {s && (<>
        <div className="grid g4" style={{ marginBottom: 14 }}>
          <Kpi n={s.today_appointments} l="Appointments today" />
          <Kpi n={s.upcoming_appointments} l="Upcoming appointments" />
          <Kpi n={s.pending_requests} l="Requests awaiting approval" tone={s.pending_requests ? "gold" : ""} />
          <Kpi n={s.total_patients} l="Total patients" />
          <Kpi n={s.new_patients_period} l="New patients (30 days)" />
          <Kpi n={s.active_treatment_plans} l="Active treatment plans" />
          <Kpi n={s.patients_in_multi_session_plans} l="Patients on long / multi-session plans" />
          <Kpi n={s.followups_overdue} l={`Follow-ups overdue (${s.followups_due} due or overdue)`} tone={s.followups_overdue ? "warn" : ""} />
          <Kpi n={s.completed_period} l="Completed (30 days)" />
          <Kpi n={s.cancelled_period} l="Cancelled (30 days)" />
          <Kpi n={s.no_show_period} l="No-shows (30 days)" />
          <Kpi n={s.unread_notifications} l="Unread notifications" tone={s.unread_notifications ? "gold" : ""} />
        </div>
        <div className="grid g2">
          <div className="card"><h2>Today's schedule</h2>
            {s.today_list.length === 0 ? <div className="empty">No appointments today.</div> :
              <table><tbody>{s.today_list.map((a) => (
                <tr key={a.id}><td style={{ width: 90 }}><b>{fmtTime(a.start_time)}</b></td><td>{a.full_name}<div className="tiny muted">{a.patient_concern || ""}</div></td><td className="right"><Pill v={a.status} /></td></tr>))}</tbody></table>}
            <p style={{ marginBottom: 0 }}><Link href="/dashboard/appointments">All appointments →</Link></p>
          </div>
          <div className="card"><h2>Unread notifications</h2>
            {!n || n.length === 0 ? <div className="empty">Nothing new.</div> : n.map((x) => (
              <div className="notif" key={x.id}><div className="grow"><b>{x.title}</b><div className="muted tiny">{x.message}</div></div></div>))}
            <p style={{ marginBottom: 0 }}><Link href="/dashboard/notifications">Open notifications →</Link></p>
          </div>
        </div>
      </>)}
    </Page>
  );
}
