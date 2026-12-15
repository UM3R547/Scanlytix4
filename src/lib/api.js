// Thin client for the Flask API (served from /api on Vercel, proxied by Vite in development).
const KEY = "scanlytix-token";
export const getToken = () => { try { return localStorage.getItem(KEY); } catch (e) { return null; } };
export const setToken = (t) => { try { t ? localStorage.setItem(KEY, t) : localStorage.removeItem(KEY); } catch (e) {} };

export async function api(path, { json, form, method, raw } = {}) {
  const headers = {};
  if (getToken()) headers.Authorization = "Bearer " + getToken();
  const opts = { headers, method: method || (json || form ? "POST" : "GET") };
  if (json) { headers["Content-Type"] = "application/json"; opts.body = JSON.stringify(json); }
  if (form) opts.body = form;
  const res = await fetch("/api" + path, opts);
  if (!res.ok) {
    const e = new Error((await res.json().catch(() => ({}))).error || "Request failed");
    e.status = res.status; throw e;
  }
  return raw ? res : res.json();
}
