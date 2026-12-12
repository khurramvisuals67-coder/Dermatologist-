"use client";
import { useState } from "react";
import { Bar, BarChart, CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis, Pie, PieChart, Cell } from "recharts";
import { api } from "../../../lib/api";
import { Kpi, Page, useLoad } from "../../../components/ui";

const C = { total: "#0f5f5a", completed: "#2b7a4b", cancelled: "#b3392f", no_show: "#b8873b" };
const PIE = ["#0f5f5a", "#b8873b", "#2b7a4b", "#b3392f", "#6b7fd7", "#8a8a8a"];
const short = (d, g) => new Date(d + "T00:00:00").toLocaleDateString("en-GB", g === "month" ? { month: "short", year: "2-digit" } : { day: "2-digit", month: "short" });

export default function Analytics() {
  const [g, setG] = useState("week");
  const { data, error, loading } = useLoad(() => api(`/api/analytics?granularity=${g}`), [g]);
  const A = data;
  const nr = A && A.new_vs_returning;
  return (
    <Page title="Analytics" sub={A && `${A.period.from} to ${A.period.to}`} error={error} loading={loading}
      actions={<div className="tabs" style={{ margin: 0, border: 0 }}>{["day", "week", "month"].map((x) => <button key={x} className={g === x ? "on" : ""} onClick={() => setG(x)}>{{ day: 'Daily', week: 'Weekly', month: 'Monthly' }[x]}</button>)}</div>}>
      {A && (<>
        <div className="grid g4" style={{ marginBottom: 14 }}>
          <Kpi n={nr.new} l="New patients in period" /><Kpi n={nr.returning} l="Returning patients in period" />
          <Kpi n={A.followups.overdue} l="Follow-ups overdue" tone={A.followups.overdue ? "warn" : ""} /><Kpi n={A.followups.completed_sessions_in_period} l="Sessions completed in period" />
        </div>
        <div className="grid g2">
          <div className="card"><h2>Appointments over time</h2><div style={{ height: 280 }}><ResponsiveContainer>
            <LineChart data={A.appointments_over_time.map((r) => ({ ...r, label: short(r.bucket, g) }))}><CartesianGrid stroke="#eee" /><XAxis dataKey="label" fontSize={12} /><YAxis allowDecimals={false} fontSize={12} /><Tooltip /><Legend />
              <Line dataKey="total" name="Booked" stroke={C.total} strokeWidth={2} dot={false} /><Line dataKey="completed" name="Completed" stroke={C.completed} dot={false} /><Line dataKey="cancelled" name="Cancelled" stroke={C.cancelled} dot={false} /><Line dataKey="no_show" name="No-show" stroke={C.no_show} dot={false} /></LineChart></ResponsiveContainer></div>
            {A.appointments_over_time.length === 0 && <div className="empty">No appointments in this period.</div>}</div>
          <div className="card"><h2>New patients over time</h2><div style={{ height: 280 }}><ResponsiveContainer>
            <BarChart data={A.patients_over_time.map((r) => ({ ...r, label: short(r.bucket, g) }))}><CartesianGrid stroke="#eee" /><XAxis dataKey="label" fontSize={12} /><YAxis allowDecimals={false} fontSize={12} /><Tooltip /><Bar dataKey="total" name="New patients" fill="#0f5f5a" radius={[4, 4, 0, 0]} /></BarChart></ResponsiveContainer></div></div>
          <div className="card"><h2>Most requested treatments / concerns</h2><div style={{ height: 300 }}><ResponsiveContainer>
            <BarChart layout="vertical" data={A.top_treatments} margin={{ left: 30 }}><CartesianGrid stroke="#eee" /><XAxis type="number" allowDecimals={false} fontSize={12} /><YAxis dataKey="name" type="category" width={150} fontSize={12} /><Tooltip /><Bar dataKey="count" name="Appointments" fill="#b8873b" radius={[0, 4, 4, 0]} /></BarChart></ResponsiveContainer></div></div>
          <div className="card"><h2>Appointment outcomes</h2><div style={{ height: 300 }}><ResponsiveContainer>
            <PieChart><Pie data={A.status_breakdown} dataKey="count" nameKey="status" innerRadius={55} outerRadius={95} label={(e) => `${e.status.replace("_", " ")} (${e.count})`}>{A.status_breakdown.map((_, i) => <Cell key={i} fill={PIE[i % PIE.length]} />)}</Pie><Tooltip /></PieChart></ResponsiveContainer></div></div>
        </div>
      </>)}
    </Page>
  );
}
