"use client";
import { useState } from "react";
import { api } from "../../../lib/api";
import { Msg, Page, Pill, useLoad } from "../../../components/ui";

export default function ContentReview() {
  const { data, error, loading, reload } = useLoad(() => api("/api/content-review"));
  const [tab, setTab] = useState("flags"); const [msg, setMsg] = useState(null); const [open, setOpen] = useState({});
  const act = (path, body) => async () => { try { await api(path, { method: "PATCH", body }); reload(); } catch (e) { setMsg({ text: e.message }); } };
  const D = data || { flags: [], information: [], prices: [], mappings: [] };
  const pend = { flags: D.flags.filter((f) => f.status === "open").length, information: D.information.filter((i) => i.review_status === "needs_review").length, prices: D.prices.length, mappings: D.mappings.length };
  return (
    <Page title="Content review" sub="Nothing marked 'needs review' is ever shown to patients. Approve only what the clinic has confirmed." error={error} loading={loading}>
      <Msg m={msg} />
      <div className="tabs">{[["flags", "Conflicts & open questions"], ["information", "Treatment information"], ["prices", "Prices to confirm"], ["mappings", "Concern → treatment links"]].map(([k, l]) =>
        <button key={k} className={tab === k ? "on" : ""} onClick={() => setTab(k)}>{l} ({pend[k]})</button>)}</div>
      <div className="card">
        {tab === "flags" && (D.flags.length === 0 ? <div className="empty">No flags.</div> : D.flags.map((f) => (
          <div className="notif" key={f.id}><div className="grow"><div className="row"><b>{f.topic}</b><Pill v={f.severity} /><Pill v={f.status} /></div><div className="muted">{f.detail}</div></div>
            <div>{f.status === "open" ? <button className="btn sm primary" onClick={act(`/api/review-flags/${f.id}?resolved=true`)}>Mark resolved</button> : <button className="btn sm" onClick={act(`/api/review-flags/${f.id}?resolved=false`)}>Re-open</button>}</div></div>)))}
        {tab === "information" && (D.information.length === 0 ? <div className="empty">Nothing here.</div> : D.information.map((i) => (
          <div className="notif" key={i.id}><div className="grow"><div className="row"><b>{i.treatment_name}</b><span className="pill">{i.information_type?.replace(/_/g, " ")}</span><Pill v={i.review_status} /></div>
            <div style={{ whiteSpace: "pre-wrap", marginTop: 4 }}>{i.answer}</div>{i.source_reference && <div className="tiny muted">Source: {i.source_reference}</div>}</div>
            <div className="row" style={{ alignItems: "flex-start" }}>{i.review_status !== "approved" && <button className="btn sm primary" onClick={act(`/api/treatment-information/${i.id}`, { review_status: "approved", approved_by: "Clinic (dashboard)" })}>Approve</button>}
              {i.review_status !== "rejected" && <button className="btn sm danger" onClick={act(`/api/treatment-information/${i.id}`, { review_status: "rejected" })}>Reject</button>}</div></div>)))}
        {tab === "prices" && (D.prices.length === 0 ? <div className="empty">All prices are approved.</div> : D.prices.map((p) => (
          <div className="notif" key={p.id}><div className="grow"><b>{p.treatment_name}</b>{p.variant_name ? ` · ${p.variant_name}` : ""}: {p.price_pkr != null ? `Rs. ${p.price_pkr.toLocaleString()}` : "no price"} <Pill v={p.review_status} />
            <div className="tiny muted">{p.price_note}</div></div>
            <div><button className="btn sm primary" onClick={act(`/api/treatment-prices/${p.id}`, { review_status: "approved" })}>Approve &amp; show to patients</button></div></div>)))}
        {tab === "mappings" && (D.mappings.length === 0 ? <div className="empty">All links are approved.</div> : D.mappings.map((m) => (
          <div className="notif" key={m.id}><div className="grow"><b>{m.concern_name}</b> → {m.treatment_name}{m.variant_names?.length ? ` (${m.variant_names.join(", ")})` : ""} <Pill v={m.review_status} /><div className="tiny muted">{m.source_reference}</div></div>
            <div className="row"><button className="btn sm primary" onClick={act(`/api/treatment-concerns/${m.id}`, { review_status: "approved" })}>Approve</button><button className="btn sm danger" onClick={act(`/api/treatment-concerns/${m.id}`, { review_status: "rejected" })}>Reject</button></div></div>)))}
      </div>
    </Page>
  );
}
