import { Link, useNavigate } from "react-router-dom";
import { Check } from "lucide-react";
import { useApp, isClinician } from "../../context/AppContext.jsx";
import { scanLabel } from "../../lib/analysis.js";
import { fmtDate } from "../../lib/format.js";
import PageHead from "../../components/portal/PageHead.jsx";
import { StatusBadge } from "../../components/ui.jsx";
import Reveal from "../../components/Reveal.jsx";

const TRACK = ["Request sent", "In review", "Report ready"];

export default function Requests() {
  const { scans, user, reviewScan, toast } = useApp();
  const clin = isClinician(user);
  const nav = useNavigate();
  const rows = scans.filter((s) => s.stage === "requested" || s.stage === "reported").sort((a, b) => b.id - a.id);
  const review = async (s, status) => { try { await reviewScan(s, status); toast(status === "approved" ? "Review approved" : "Marked as needs revision"); } catch (e) { toast(e.message); } };
  return (
    <div>
      <PageHead title="Requests" sub="Scans you sent to a radiologist, and how far each one has come." />
      <div className="note glass" style={{ marginBottom: 18 }}>{clin ? "Open a request to read the AI result, then approve it or mark it as needing revision." : "A doctor or radiologist will review your scan here. You will see the status update when they finish."}</div>
      {rows.length ? (
        <div className="stack">
          {rows.map((s, i) => {
            const at = s.stage === "reported" ? 3 : 2;
            return (
              <Reveal className="req glass" key={s.id} delay={i * 80}>
                <div className="req-h"><div><h3>{scanLabel(s)}</h3><p className="mu small">{s.file} · Uploaded {fmtDate(s.date)}{clin && s.patientName ? " · " + s.patientName : ""}</p></div><StatusBadge stage={s.stage} /></div>
                <ol className="track">{TRACK.map((t, k) => <li key={t} className={k < at - (s.stage === "reported" ? 0 : 1) ? "done" : k === at - 1 ? "cur" : ""}><span>{k < at - 1 || s.stage === "reported" ? <Check size={14} /> : k + 1}</span>{t}</li>)}</ol>
                <div className="acts">
                  {s.stage === "requested" ? (<><button className="btn sm out" onClick={() => nav("/scans/" + s.id)}>View result</button>{clin && <><button className="btn sm" onClick={() => review(s, "approved")}>Approve</button><button className="btn sm out" onClick={() => review(s, "needs_revision")}>Needs revision</button></>}</>) : <button className="btn sm" onClick={() => nav("/reports/" + s.id)}>Open report</button>}
                </div>
              </Reveal>
            );
          })}
        </div>
      ) : <div className="glass empty">No requests yet. Analyze a scan, then choose “Ask a radiologist to review”. <Link className="ul" to="/upload">Upload a scan</Link></div>}
    </div>
  );
}
