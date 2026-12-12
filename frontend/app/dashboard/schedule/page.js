"use client";
import { useState } from "react";
import { api, fmtDate, iso } from "../../../lib/api";
import { Field, Modal, Msg, Page, useLoad } from "../../../components/ui";

const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
const hm = (t) => (t ? t.slice(0, 5) : "");

export default function Schedule() {
  const { data, error, loading, reload } = useLoad(() => api("/api/doctors"));
  const { data: settings } = useLoad(() => api("/api/settings"));
  const [msg, setMsg] = useState(null); const [exc, setExc] = useState(null);
  return (
    <Page title="Doctor schedule" sub="Patients can only book inside these hours. Times are Asia/Karachi wall-clock." error={error} loading={loading}>
      <Msg m={msg} />
      {(data || []).map((d) => (
        <div className="card" key={d.id} style={{ marginBottom: 14 }}>
          <div className="row" style={{ marginBottom: 8 }}><h2 style={{ margin: 0 }}>{d.name}</h2>{!d.is_name_confirmed && <span className="pill test">name to be confirmed</span>}</div>
          {settings?.opening_hours_text && !settings.opening_hours_text.is_confirmed && <div className="alert warn">These hours are TEST values. Please edit them to the clinic's real timings (they are not confirmed).</div>}
          <div className="tablewrap"><table><thead><tr><th>Day</th><th>Open</th><th>Close</th><th>Slot (min)</th><th>Break</th><th>On</th><th></th></tr></thead>
            <tbody>{DAYS.map((name, wd) => <Row key={wd} name={name} wd={wd} doc={d} sched={d.schedules.find((s) => s.weekday === wd)} onSaved={() => { setMsg({ type: "ok", text: `${name} saved.` }); reload(); }} onErr={(e) => setMsg({ text: e })} />)}</tbody></table></div>
          <h3 style={{ margin: "18px 0 8px" }}>Leave, holidays and blocked time</h3>
          {d.exceptions.length === 0 ? <div className="muted tiny">None upcoming.</div> : d.exceptions.map((e) => (
            <div className="row" key={e.id} style={{ padding: "4px 0" }}><b>{fmtDate(e.exception_date)}</b><span className="pill">{e.exception_type.replace("_", " ")}</span><span className="muted tiny">{e.start_time ? `${hm(e.start_time)}-${hm(e.end_time)}` : "all day"} {e.note || ""}</span>
              <button className="btn sm danger" onClick={async () => { await api(`/api/exceptions/${e.id}`, { method: "DELETE" }); reload(); }}>Remove</button></div>))}
          <p><button className="btn" onClick={() => setExc(d)}>+ Add leave / holiday / blocked time</button></p>
        </div>))}
      {exc && <ExcModal doc={exc} onClose={() => setExc(null)} onDone={() => { setExc(null); reload(); }} />}
    </Page>
  );
}

function Row({ name, wd, doc, sched, onSaved, onErr }) {
  const [f, setF] = useState({ start_time: hm(sched?.start_time) || "10:00", end_time: hm(sched?.end_time) || "17:00", slot_duration_minutes: sched?.slot_duration_minutes || 30, break_start: hm(sched?.break_start), break_end: hm(sched?.break_end), is_active: sched ? sched.is_active : false });
  const set = (k) => (e) => setF({ ...f, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value });
  async function save() {
    try { await api(`/api/doctors/${doc.id}/schedules/${wd}`, { method: "PUT", body: { ...f, slot_duration_minutes: +f.slot_duration_minutes, break_start: f.break_start || null, break_end: f.break_end || null } }); onSaved(); }
    catch (e) { onErr(`${name}: ${e.message}`); }
  }
  return (<tr><td><b>{name}</b></td><td><input type="time" value={f.start_time} onChange={set("start_time")} /></td><td><input type="time" value={f.end_time} onChange={set("end_time")} /></td>
    <td><input type="number" min="5" max="240" step="5" style={{ width: 70 }} value={f.slot_duration_minutes} onChange={set("slot_duration_minutes")} /></td>
    <td><div className="row" style={{ gap: 4 }}><input type="time" value={f.break_start} onChange={set("break_start")} /><input type="time" value={f.break_end} onChange={set("break_end")} /></div></td>
    <td><input type="checkbox" checked={f.is_active} onChange={set("is_active")} /></td><td><button className="btn sm primary" onClick={save}>Save</button></td></tr>);
}

function ExcModal({ doc, onClose, onDone }) {
  const [f, setF] = useState({ exception_date: iso(new Date()), exception_type: "leave", start_time: "", end_time: "", note: "" }); const [err, setErr] = useState("");
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });
  async function go() { const b = { ...f }; Object.keys(b).forEach((k) => b[k] === "" && (b[k] = null)); try { await api(`/api/doctors/${doc.id}/exceptions`, { method: "POST", body: b }); onDone(); } catch (e) { setErr(e.message); } }
  return (<Modal title="Add exception" onClose={onClose}><Msg m={err && { text: err }} />
    <Field label="Date"><input type="date" value={f.exception_date} onChange={set("exception_date")} /></Field>
    <Field label="Type"><select value={f.exception_type} onChange={set("exception_type")}><option value="leave">Doctor on leave</option><option value="holiday">Clinic holiday</option><option value="blocked">Blocked time</option><option value="extra_hours">Extra hours</option></select></Field>
    <div className="grid g2"><Field label="From (blank = all day)"><input type="time" value={f.start_time} onChange={set("start_time")} /></Field><Field label="To"><input type="time" value={f.end_time} onChange={set("end_time")} /></Field></div>
    <Field label="Note"><input value={f.note} onChange={set("note")} maxLength={200} /></Field>
    <div className="row"><button className="btn primary" onClick={go}>Add</button><button className="btn" onClick={onClose}>Cancel</button></div></Modal>);
}
