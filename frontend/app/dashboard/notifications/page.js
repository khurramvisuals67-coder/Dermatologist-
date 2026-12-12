"use client";
import { useState } from "react";
import Link from "next/link";
import { api, fmtDateTime } from "../../../lib/api";
import { Msg, Page, Pill, useLoad } from "../../../components/ui";

const LABEL = { new_appointment_request: "Appointment request", appointment_confirmed: "Confirmed", appointment_cancelled: "Cancelled", appointment_rescheduled: "Rescheduled", appointment_upcoming: "Upcoming appointment", followup_due: "Follow-up due", followup_overdue: "Follow-up overdue", staff_task: "Task", patient_note: "Patient note" };

export default function Notifications() {
  const [unread, setUnread] = useState(false);
  const { data, error, loading, reload } = useLoad(() => api(`/api/notifications?unread=${unread}`), [unread]);
  const [msg, setMsg] = useState(null);
  const call = (path, ok) => async () => { try { await api(path, { method: "POST" }); if (ok) setMsg({ type: "ok", text: ok }); reload(); } catch (e) { setMsg({ text: e.message }); } };
  async function runScheduler() {
    try { const r = await api("/api/admin/run-scheduler", { method: "POST" }); setMsg({ type: "ok", text: `Scheduler ran: ${r.followup_due} due, ${r.followup_overdue} overdue, ${r.appointment_upcoming} upcoming (duplicates are never created twice).` }); reload(); }
    catch (e) { setMsg({ text: e.message }); }
  }
  return (
    <Page title="Notifications" sub="In-app only. WhatsApp / SMS are not part of this prototype." error={error} loading={loading}
      actions={<><button className="btn" onClick={runScheduler}>Run follow-up check now</button><button className="btn" onClick={call("/api/notifications/read-all", "All marked read")}>Mark all read</button></>}>
      <Msg m={msg} />
      <div className="tabs"><button className={!unread ? "on" : ""} onClick={() => setUnread(false)}>All</button><button className={unread ? "on" : ""} onClick={() => setUnread(true)}>Unread</button></div>
      <div className="card">
        {data && data.length === 0 && <div className="empty">No notifications.</div>}
        {(data || []).map((n) => (
          <div key={n.id} className={`notif ${n.is_read ? "" : "unread"}`}>
            <div className="grow">
              <div className="row"><b>{n.title}</b><span className="pill">{LABEL[n.notification_type] || n.notification_type}</span>{n.acknowledged_at && <Pill v="approved">Acknowledged</Pill>}</div>
              <div className="muted" style={{ marginTop: 2 }}>{n.message}</div>
              <div className="tiny muted">{fmtDateTime(n.created_at)}{n.patient_id && <> · <Link href={`/dashboard/patients/${n.patient_id}`}>{n.patient_name || "Open patient"}</Link></>}</div>
            </div>
            <div className="row" style={{ alignItems: "flex-start" }}>
              {!n.is_read && <button className="btn sm" onClick={call(`/api/notifications/${n.id}/read`)}>Mark read</button>}
              {!n.acknowledged_at && <button className="btn sm primary" onClick={call(`/api/notifications/${n.id}/acknowledge`)}>Acknowledge</button>}
            </div>
          </div>))}
      </div>
    </Page>
  );
}
