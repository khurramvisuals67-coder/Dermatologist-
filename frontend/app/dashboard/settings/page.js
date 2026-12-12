"use client";
import { useState } from "react";
import { api } from "../../../lib/api";
import { Msg, Page, Pill, useLoad } from "../../../components/ui";

const show = (v) => (v === null || v === undefined ? "" : typeof v === "string" ? v : JSON.stringify(v));
function parse(txt) { const t = txt.trim(); if (t === "") return null; try { return JSON.parse(t); } catch { return t; } }

export default function Settings() {
  const { data, error, loading, reload } = useLoad(() => api("/api/settings"));
  const [msg, setMsg] = useState(null);
  return (
    <Page title="Clinic settings" sub="Values marked 'not confirmed' are test placeholders or unknown. The chatbot says 'clinic to confirm' for them." error={error} loading={loading}>
      <Msg m={msg} />
      <div className="card tablewrap"><table><thead><tr><th>Setting</th><th>Value</th><th>Status</th><th></th></tr></thead>
        <tbody>{Object.values(data || {}).map((s) => <Row key={s.key} s={s} onDone={(m) => { setMsg(m); reload(); }} />)}</tbody></table></div>
    </Page>
  );
}
function Row({ s, onDone }) {
  const [v, setV] = useState(show(s.value)); const [ok, setOk] = useState(s.is_confirmed);
  async function save() {
    try { await api(`/api/settings/${s.key}`, { method: "PUT", body: { value: parse(v), is_confirmed: ok } }); onDone({ type: "ok", text: `${s.key} saved.` }); }
    catch (e) { onDone({ text: e.message }); }
  }
  return (<tr><td><b>{s.key.replace(/_/g, " ")}</b>{s.note && <div className="tiny muted">{s.note}</div>}</td>
    <td style={{ width: "40%" }}>{s.key === "confirmation_mode" ? <select value={v} onChange={(e) => setV(e.target.value)}><option value="staff_approval">staff_approval</option><option value="auto_confirm">auto_confirm</option></select> : <input style={{ width: "100%" }} value={v} onChange={(e) => setV(e.target.value)} placeholder="unknown / clinic to confirm" />}</td>
    <td><label style={{ textTransform: "none", fontSize: 13 }}><input type="checkbox" checked={ok} onChange={(e) => setOk(e.target.checked)} /> confirmed</label>{!s.is_confirmed && <Pill v="needs_review">not confirmed</Pill>}</td>
    <td><button className="btn sm primary" onClick={save}>Save</button></td></tr>);
}
