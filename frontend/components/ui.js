"use client";
import { useCallback, useEffect, useState } from "react";
import { STATUS_LABEL } from "../lib/api";

export function Pill({ v, children }) {
  return <span className={`pill ${v}`}>{children ?? STATUS_LABEL[v] ?? String(v).replace(/_/g, " ")}</span>;
}
export function Modal({ title, onClose, children }) {
  useEffect(() => { const h = (e) => e.key === "Escape" && onClose(); window.addEventListener("keydown", h); return () => window.removeEventListener("keydown", h); }, [onClose]);
  return (<div className="modal-bg" onMouseDown={(e) => e.target === e.currentTarget && onClose()}><div className="modal" role="dialog" aria-modal="true"><h2>{title}</h2>{children}</div></div>);
}
export function Field({ label, children }) { return <div className="field"><label>{label}</label>{children}</div>; }
export function Kpi({ n, l, tone }) { return <div className={`card kpi ${tone || ""}`}><div className="n">{n ?? "-"}</div><div className="l">{l}</div></div>; }
export function Msg({ m }) { return m ? <div className={`alert ${m.type === "ok" ? "ok" : m.type === "warn" ? "warn" : "err"}`}>{m.text}</div> : null; }

/** Load data on mount / when deps change. */
export function useLoad(fn, deps = []) {
  const [data, setData] = useState(null); const [error, setError] = useState(""); const [loading, setLoading] = useState(true);
  const run = useCallback(async () => { setLoading(true); setError(""); try { setData(await fn()); } catch (e) { setError(e.message); } setLoading(false); }, deps); // eslint-disable-line
  useEffect(() => { run(); }, [run]);
  return { data, error, loading, reload: run };
}
export function Page({ title, sub, actions, error, loading, children }) {
  return (<>
    <div className="pagehead"><div><h1>{title}</h1>{sub && <p className="muted" style={{ margin: "4px 0 0" }}>{sub}</p>}</div><div className="row">{actions}</div></div>
    {error && <div className="alert err">{error}</div>}
    {loading && !children ? <div className="empty">Loading...</div> : children}
  </>);
}
