// Default: same origin. next.config.mjs proxies /api/* to the backend, so one public URL (e.g. ngrok) serves everything.
export const API = process.env.NEXT_PUBLIC_API_URL || "";

const KEY = "clinicflow_staff_token";
export const getToken = () => { try { return localStorage.getItem(KEY); } catch { return null; } };
export const setToken = (t) => { try { t ? localStorage.setItem(KEY, t) : localStorage.removeItem(KEY); } catch {} };

export async function api(path, { method = "GET", body, auth = true, headers: extra } = {}) {
  const headers = { "content-type": "application/json", ...(extra || {}) };
  if (auth) { const t = getToken(); if (t) headers.authorization = `Bearer ${t}`; }
  let res;
  try {
    res = await fetch(`${API}${path}`, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
  } catch {
    throw new Error("Cannot reach the ClinicFlow server. Is the backend running?");
  }
  if (res.status === 401 && auth) { setToken(null); if (typeof window !== "undefined") window.location.href = "/login"; throw new Error("Session expired"); }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const d = data.detail;
    throw new Error(typeof d === "string" ? d : Array.isArray(d) ? d.map((e) => `${(e.loc || []).slice(-1)[0]}: ${e.msg}`).join("; ") : `Request failed (${res.status})`);
  }
  return data;
}

export const fmtDate = (d) => d ? new Date(d + (String(d).length === 10 ? "T00:00:00" : "")).toLocaleDateString("en-GB", { weekday: "short", day: "2-digit", month: "short", year: "numeric" }) : "-";
export const fmtTime = (t) => { if (!t) return ""; const [h, m] = t.split(":").map(Number); return `${(h % 12) || 12}:${String(m).padStart(2, "0")} ${h < 12 ? "AM" : "PM"}`; };
export const fmtDateTime = (d) => d ? new Date(d).toLocaleString("en-GB", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" }) : "-";
export const iso = (d) => d.toISOString().slice(0, 10);
export const STATUS_LABEL = { requested: "Requested", pending_approval: "Awaiting approval", confirmed: "Confirmed", completed: "Completed", cancelled: "Cancelled", no_show: "No-show", rescheduled: "Rescheduled" };
