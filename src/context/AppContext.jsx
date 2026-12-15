import { createContext, useContext, useEffect, useState } from "react";
import { today, build } from "../lib/analysis.js";
import { api, getToken, setToken } from "../lib/api.js";

const Ctx = createContext(null);
export const useApp = () => useContext(Ctx);

const read = (k, fallback) => {
  try { const j = localStorage.getItem(k); if (j) return JSON.parse(j); } catch (e) {}
  return fallback;
};
const write = (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) {} };
const cap = (r) => r.charAt(0).toUpperCase() + r.slice(1);
export const isClinician = (u) => !!u && ["Doctor", "Radiologist"].includes(u.role);

// Convert an API scan row into the shape the pages use.
const toScan = (r) => {
  const sc = r.scores && ["nodule", "infection", "inflammation"].every((k) => r.scores[k] != null)
    ? Object.fromEntries(Object.entries(r.scores).map(([k, v]) => [k, Math.round(v)])) : null;
  return {
    id: r.scan_id, file: r.file_name, date: (r.upload_date || "").slice(0, 10), region: "Chest", stage: r.scan_status,
    symptoms: r.notes ? r.notes.split("|").filter(Boolean) : [], result: sc ? build(sc) : undefined,
    patientName: r.patient_name, reportId: r.report_id, reviewStatus: r.review_status, reviewNote: r.review_note,
    reviewer: r.reviewer, reportedAt: r.reviewed_at ? r.reviewed_at.slice(0, 10) : undefined,
  };
};
const profile = (u, extra = {}) => ({ age: "", sex: "", location: "", contact: "", created: today(), ...read("scanlytix-profile", {}), name: u.full_name, email: u.email, role: cap(u.role_name), ...extra });

export function AppProvider({ children }) {
  const [scans, setScans] = useState([]);
  const [user, setUser] = useState(() => (getToken() ? read("scanlytix-user", null) : null));
  const [theme, setTheme] = useState(() => localStorage.getItem("scanlytix-theme") || "light");
  const [msg, setMsg] = useState("");

  const refresh = async () => { try { setScans((await api("/scans")).scans.map(toScan)); } catch (e) { if (e.status === 401) logout(); } };
  useEffect(() => { if (user) write("scanlytix-user", user); }, [user]);
  useEffect(() => { if (getToken()) api("/me").then((r) => setUser((u) => profile(r.user, u || {}))).catch((e) => e.status === 401 && logout()); }, []);
  useEffect(() => { if (user) refresh(); else setScans([]); }, [user && user.email]);

  useEffect(() => {
    const mq = window.matchMedia("(prefers-color-scheme: dark)");
    const apply = () => {
      const dark = theme === "dark" || (theme === "system" && mq.matches);
      document.documentElement.setAttribute("data-theme", dark ? "dark" : "light");
    };
    apply();
    try { localStorage.setItem("scanlytix-theme", theme); } catch (e) {}
    mq.addEventListener("change", apply);
    return () => mq.removeEventListener("change", apply);
  }, [theme]);

  useEffect(() => {
    if (!msg) return undefined;
    const t = setTimeout(() => setMsg(""), 2400);
    return () => clearTimeout(t);
  }, [msg]);

  // Real authentication against the Flask API.
  const auth = async (path, body) => {
    const r = await api(path, { json: body });
    setToken(r.token); setUser(profile(r.user));
  };
  const signIn = (email, password) => auth("/login", { email, password });
  const signUp = (name, email, password, role) => auth("/register", { name, email, password, role: role.toLowerCase() });
  const logout = () => { setToken(null); setUser(null); setScans([]); try { localStorage.removeItem("scanlytix-user"); } catch (e) {} };

  const uploadScan = async (file) => {
    const form = new FormData(); form.append("file", file);
    const r = await api("/scans", { form }); await refresh(); return r.scan_id;
  };
  const analyze = async (id, symptoms) => { await api(`/scans/${id}/analyze`, { json: { symptoms } }); await refresh(); };
  const requestReview = async (id) => { await api(`/scans/${id}/request-review`, { method: "POST" }); await refresh(); };
  const reviewScan = async (s, status, note = "") => { await api(`/reports/${s.reportId}/review`, { json: { status, note } }); await refresh(); };
  const removeScan = async (id) => { await api("/scans/" + id, { method: "DELETE" }); await refresh(); };
  const updateProfile = (u) => { setUser(u); write("scanlytix-profile", { age: u.age, sex: u.sex, location: u.location, contact: u.contact }); };

  return (
    <Ctx.Provider value={{ scans, uploadScan, analyze, requestReview, reviewScan, removeScan, refresh, user, setUser: updateProfile, signIn, signUp, logout, theme, setTheme, msg, toast: setMsg }}>
      {children}
    </Ctx.Provider>
  );
}
