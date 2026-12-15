"""ScanLytix API (Flask). One file so it deploys cleanly as a Vercel Python function.
Database: PostgreSQL (Supabase) when DATABASE_URL is set, otherwise local SQLite for development.
All SQL lives in the Q dictionary below."""
import os, io, re, sqlite3, hashlib, random, datetime as dt
from functools import wraps
from flask import Flask, request, jsonify, Response, g
from werkzeug.security import generate_password_hash, check_password_hash
from itsdangerous import URLSafeTimedSerializer
from PIL import Image, ImageStat

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 4 * 1024 * 1024  # Vercel request limit is ~4.5 MB
ser = URLSafeTimedSerializer(os.environ.get("SECRET_KEY", "dev-secret-change-me"))
DB_URL = os.environ.get("DATABASE_URL")
SQLITE = "/tmp/scanlytix.db" if os.environ.get("VERCEL") else "scanlytix.db"
CLINICIANS = ("doctor", "radiologist")

# ----------------------------------------------------------------- schema
SCHEMA = """
CREATE TABLE IF NOT EXISTS roles (
  role_id SERIAL PRIMARY KEY, role_name VARCHAR(50) UNIQUE NOT NULL, description VARCHAR(255));
CREATE TABLE IF NOT EXISTS users (
  user_id SERIAL PRIMARY KEY, role_id INT NOT NULL REFERENCES roles(role_id),
  full_name VARCHAR(100) NOT NULL, email VARCHAR(150) UNIQUE NOT NULL, password_hash VARCHAR(255) NOT NULL,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, account_status VARCHAR(20) DEFAULT 'active');
CREATE TABLE IF NOT EXISTS scans (
  scan_id SERIAL PRIMARY KEY, uploaded_by_user_id INT NOT NULL REFERENCES users(user_id),
  patient_user_id INT REFERENCES users(user_id), file_name VARCHAR(255) NOT NULL, file_format VARCHAR(20),
  file_size INT, image_data BYTEA NOT NULL, scan_type VARCHAR(30) DEFAULT 'Chest CT', notes TEXT,
  upload_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP, scan_status VARCHAR(30) DEFAULT 'uploaded');
CREATE TABLE IF NOT EXISTS analysis_runs (
  analysis_id SERIAL PRIMARY KEY, scan_id INT NOT NULL REFERENCES scans(scan_id) ON DELETE CASCADE,
  model_name VARCHAR(100), model_version VARCHAR(50), analysis_status VARCHAR(30), preprocessing TEXT,
  started_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, completed_at TIMESTAMP);
CREATE TABLE IF NOT EXISTS predictions (
  prediction_id SERIAL PRIMARY KEY, analysis_id INT NOT NULL REFERENCES analysis_runs(analysis_id) ON DELETE CASCADE,
  disease_name VARCHAR(100), confidence_score NUMERIC(5,2), severity_level VARCHAR(30),
  prediction_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS findings (
  finding_id SERIAL PRIMARY KEY, prediction_id INT NOT NULL REFERENCES predictions(prediction_id) ON DELETE CASCADE,
  finding_type VARCHAR(100), location_description VARCHAR(255), image_region VARCHAR(255), finding_description TEXT);
CREATE TABLE IF NOT EXISTS reports (
  report_id SERIAL PRIMARY KEY, analysis_id INT UNIQUE NOT NULL REFERENCES analysis_runs(analysis_id) ON DELETE CASCADE,
  reviewed_by_user_id INT REFERENCES users(user_id), report_title VARCHAR(150), report_content TEXT,
  report_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP, review_status VARCHAR(30) DEFAULT 'pending',
  review_note TEXT, reviewed_at TIMESTAMP);
INSERT INTO roles(role_name, description) VALUES
  ('patient','Uploads and views own scans'),('doctor','Reviews AI reports'),('radiologist','Reviews AI reports'),('student','Views own scans')
ON CONFLICT (role_name) DO NOTHING;
"""

# ----------------------------------------------------------------- queries
VIS = "(%s=1 OR s.uploaded_by_user_id=%s OR s.patient_user_id=%s)"  # row visibility filter
Q = {
 "user_by_email": "SELECT u.user_id,u.full_name,u.email,u.password_hash,r.role_name FROM users u JOIN roles r ON r.role_id=u.role_id WHERE u.email=%s",
 "user_by_id": "SELECT u.user_id,u.full_name,u.email,r.role_name FROM users u JOIN roles r ON r.role_id=u.role_id WHERE u.user_id=%s",
 "patient_id": "SELECT u.user_id FROM users u JOIN roles r ON r.role_id=u.role_id WHERE u.email=%s AND r.role_name='patient'",
 "add_user": "INSERT INTO users(role_id,full_name,email,password_hash) VALUES((SELECT role_id FROM roles WHERE role_name=%s),%s,%s,%s) RETURNING user_id",
 "add_scan": "INSERT INTO scans(uploaded_by_user_id,patient_user_id,file_name,file_format,file_size,image_data,scan_type,notes) VALUES(%s,%s,%s,%s,%s,%s,'Chest CT',%s) RETURNING scan_id",
 "scans": "SELECT s.scan_id,s.file_name,s.file_size,s.scan_type,s.notes,s.upload_date,s.scan_status,s.patient_user_id,p.full_name AS patient_name,"
          "r.report_id,r.review_status,r.review_note,r.reviewed_at,rv.full_name AS reviewer FROM scans s LEFT JOIN users p ON p.user_id=s.patient_user_id "
          "LEFT JOIN analysis_runs a ON a.analysis_id=(SELECT MAX(x.analysis_id) FROM analysis_runs x WHERE x.scan_id=s.scan_id) "
          "LEFT JOIN reports r ON r.analysis_id=a.analysis_id LEFT JOIN users rv ON rv.user_id=r.reviewed_by_user_id WHERE " + VIS + " ORDER BY s.upload_date DESC, s.scan_id DESC",
 "scan_scores": "SELECT a.scan_id,p.disease_name,p.confidence_score FROM predictions p JOIN analysis_runs a ON a.analysis_id=p.analysis_id JOIN scans s ON s.scan_id=a.scan_id "
                "WHERE a.analysis_id=(SELECT MAX(x.analysis_id) FROM analysis_runs x WHERE x.scan_id=a.scan_id) AND " + VIS,
 "set_notes": "UPDATE scans SET notes=%s WHERE scan_id=%s",
 "delete_scan": "DELETE FROM scans WHERE scan_id=%s",
 "scan": "SELECT s.scan_id,s.file_name,s.file_size,s.file_format,s.scan_type,s.notes,s.upload_date,s.scan_status,s.uploaded_by_user_id,s.patient_user_id,p.full_name AS patient_name "
         "FROM scans s LEFT JOIN users p ON p.user_id=s.patient_user_id WHERE s.scan_id=%s",
 "scan_image": "SELECT image_data,uploaded_by_user_id,patient_user_id FROM scans WHERE scan_id=%s",
 "scan_status": "UPDATE scans SET scan_status=%s WHERE scan_id=%s",
 "add_run": "INSERT INTO analysis_runs(scan_id,model_name,model_version,analysis_status,preprocessing) VALUES(%s,%s,%s,'running',%s) RETURNING analysis_id",
 "finish_run": "UPDATE analysis_runs SET analysis_status='completed', completed_at=CURRENT_TIMESTAMP WHERE analysis_id=%s",
 "add_pred": "INSERT INTO predictions(analysis_id,disease_name,confidence_score,severity_level) VALUES(%s,%s,%s,%s) RETURNING prediction_id",
 "add_finding": "INSERT INTO findings(prediction_id,finding_type,location_description,image_region,finding_description) VALUES(%s,%s,%s,%s,%s)",
 "add_report": "INSERT INTO reports(analysis_id,report_title,report_content) VALUES(%s,%s,%s) RETURNING report_id",
 "last_run": "SELECT * FROM analysis_runs WHERE scan_id=%s ORDER BY analysis_id DESC LIMIT 1",
 "preds": "SELECT * FROM predictions WHERE analysis_id=%s ORDER BY confidence_score DESC",
 "findings": "SELECT f.*,p.disease_name FROM findings f JOIN predictions p ON p.prediction_id=f.prediction_id WHERE p.analysis_id=%s",
 "run_report": "SELECT r.*,u.full_name AS reviewer FROM reports r LEFT JOIN users u ON u.user_id=r.reviewed_by_user_id WHERE r.analysis_id=%s",
 "reports": "SELECT r.report_id,r.report_title,r.report_date,r.review_status,a.scan_id,s.file_name FROM reports r JOIN analysis_runs a ON a.analysis_id=r.analysis_id "
            "JOIN scans s ON s.scan_id=a.scan_id WHERE " + VIS + " ORDER BY r.report_date DESC, r.report_id DESC",
 "report": "SELECT r.*,a.scan_id,s.uploaded_by_user_id,s.patient_user_id FROM reports r JOIN analysis_runs a ON a.analysis_id=r.analysis_id JOIN scans s ON s.scan_id=a.scan_id WHERE r.report_id=%s",
 "review": "UPDATE reports SET review_status=%s,review_note=%s,reviewed_by_user_id=%s,reviewed_at=CURRENT_TIMESTAMP WHERE report_id=%s",
 "stats": "SELECT COUNT(*) AS total, COALESCE(SUM(CASE WHEN s.scan_status='analyzed' THEN 1 ELSE 0 END),0) AS analyzed FROM scans s WHERE " + VIS,
 "pending": "SELECT COUNT(*) AS n FROM reports r JOIN analysis_runs a ON a.analysis_id=r.analysis_id JOIN scans s ON s.scan_id=a.scan_id WHERE r.review_status='pending' AND " + VIS,
}

# ----------------------------------------------------------------- db helpers
def _clean(row):
    return {k: (v.isoformat() if isinstance(v, (dt.datetime, dt.date)) else bytes(v) if isinstance(v, memoryview) else
                float(v) if v.__class__.__name__ == "Decimal" else v) for k, v in dict(row).items()}

def _connect():
    if DB_URL:
        import psycopg2, psycopg2.extras
        return psycopg2.connect(DB_URL, cursor_factory=psycopg2.extras.RealDictCursor)
    con = sqlite3.connect(SQLITE); con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    return con

def run(sql, args=(), one=False):
    con = _connect()
    try:
        cur = con.cursor()
        cur.execute(sql if DB_URL else sql.replace("%s", "?"), args)
        rows = [_clean(r) for r in cur.fetchall()] if cur.description else []
        con.commit()
        return (rows[0] if rows else None) if one else rows
    finally:
        con.close()

_ready = False
@app.before_request
def init_db():
    global _ready
    if _ready: return
    if DB_URL:
        con = _connect(); con.cursor().execute(SCHEMA); con.commit(); con.close()
    else:
        con = sqlite3.connect(SQLITE)
        con.executescript(SCHEMA.replace("SERIAL PRIMARY KEY", "INTEGER PRIMARY KEY AUTOINCREMENT").replace("BYTEA", "BLOB"))
        con.commit(); con.close()
    _ready = True

# ----------------------------------------------------------------- auth
def err(msg, code=400): return jsonify(error=msg), code

def auth(roles=None):
    def deco(f):
        @wraps(f)
        def wrap(*a, **k):
            try: uid = ser.loads(request.headers.get("Authorization", "").split(" ", 1)[1], max_age=7 * 86400)
            except Exception: return err("Please sign in again.", 401)
            u = run(Q["user_by_id"], (uid,), one=True)
            if not u: return err("Account not found.", 401)
            if roles and u["role_name"] not in roles: return err("Your role cannot do this.", 403)
            g.user = u
            return f(*a, **k)
        return wrap
    return deco

def vis():  # parameters for the VIS filter
    u = g.user; return (1 if u["role_name"] in CLINICIANS else 0, u["user_id"], u["user_id"])

def can_see(row):
    u = g.user
    return u["role_name"] in CLINICIANS or u["user_id"] in (row["uploaded_by_user_id"], row["patient_user_id"])

def public(u): return {k: u[k] for k in ("user_id", "full_name", "email", "role_name")}

@app.post("/api/register")
def register():
    d = request.get_json(silent=True) or {}
    name, email, pw, role = (d.get("name") or "").strip(), (d.get("email") or "").strip().lower(), d.get("password") or "", d.get("role")
    if len(name) < 2: return err("Please enter your full name.")
    if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email): return err("Enter a valid email address.")
    if len(pw) < 8: return err("Password must be at least 8 characters.")
    if role not in ("patient", "doctor", "radiologist", "student"): return err("Choose a valid role.")
    if run(Q["user_by_email"], (email,), one=True): return err("That email is already registered.", 409)
    uid = run(Q["add_user"], (role, name, email, generate_password_hash(pw)), one=True)["user_id"]
    return jsonify(token=ser.dumps(uid), user=public(run(Q["user_by_id"], (uid,), one=True)))

@app.post("/api/login")
def login():
    d = request.get_json(silent=True) or {}
    u = run(Q["user_by_email"], ((d.get("email") or "").strip().lower(),), one=True)
    if not u or not check_password_hash(u["password_hash"], d.get("password") or ""): return err("Incorrect email or password.", 401)
    return jsonify(token=ser.dumps(u["user_id"]), user=public(u))

@app.get("/api/me")
@auth()
def me(): return jsonify(user=g.user)

# ----------------------------------------------------------------- feature 1: upload + history
@app.post("/api/scans")
@auth()
def upload():
    f = request.files.get("file")
    if not f or not f.filename: return err("Choose a JPG CT image to upload.")
    if not f.filename.lower().endswith((".jpg", ".jpeg")): return err("Only JPG/JPEG files are supported.")
    data = f.read()
    if not data.startswith(b"\xff\xd8\xff"): return err("This file is not a valid JPEG image.")
    try:
        Image.open(io.BytesIO(data)).verify()
        w, h = Image.open(io.BytesIO(data)).size
    except Exception: return err("The image is corrupted or unreadable.")
    if min(w, h) < 64: return err("Image is too small (minimum 64×64 pixels).")
    patient = g.user["user_id"] if g.user["role_name"] not in CLINICIANS else None
    email = (request.form.get("patient_email") or "").strip().lower()
    if g.user["role_name"] in CLINICIANS and email:
        p = run(Q["patient_id"], (email,), one=True)
        if not p: return err("No registered patient with that email. Leave it blank to upload without a patient link.")
        patient = p["user_id"]
    sid = run(Q["add_scan"], (g.user["user_id"], patient, f.filename[:255], "JPG", len(data), data, (request.form.get("notes") or "")[:500]), one=True)["scan_id"]
    return jsonify(scan_id=sid), 201

CAT = {"Lung nodule": "nodule", "Infection": "infection", "Inflammation": "inflammation"}

@app.get("/api/scans")
@auth()
def scans():
    rows, sc = run(Q["scans"], vis()), {}
    for r in run(Q["scan_scores"], vis()): sc.setdefault(r["scan_id"], {})[CAT.get(r["disease_name"], r["disease_name"])] = r["confidence_score"]
    for r in rows: r["scores"] = sc.get(r["scan_id"])
    return jsonify(scans=rows)

@app.get("/api/stats")
@auth()
def stats():
    s = run(Q["stats"], vis(), one=True)
    return jsonify(total=s["total"], analyzed=s["analyzed"], pending=run(Q["pending"], vis(), one=True)["n"])

@app.get("/api/scans/<int:sid>/image")
@auth()
def image(sid):
    r = run(Q["scan_image"], (sid,), one=True)
    if not r or not can_see(r): return err("Scan not found.", 404)
    return Response(bytes(r["image_data"]), mimetype="image/jpeg")

# ----------------------------------------------------------------- feature 2: analysis
MODEL_NAME, MODEL_VERSION = "ScanLytix Demo Simulator", "0.1-SIMULATED"

def run_model(data):
    """Plug a real trained model in here. It must return [(disease, confidence 0-100, [(lobe, x, y, w, h)])].
    The built-in version is a SIMULATION: deterministic pseudo-random scores, NOT a medical prediction."""
    rng = random.Random(hashlib.sha256(data).hexdigest())
    lobes = ["Right upper lobe", "Right middle lobe", "Right lower lobe", "Left upper lobe", "Left lower lobe"]
    out = []
    for name in ("Lung nodule", "Infection", "Inflammation"):
        conf = round(rng.uniform(8, 94), 2)
        regs = [(rng.choice(lobes), round(rng.uniform(.15, .65), 2), round(rng.uniform(.2, .65), 2), .18, .18)] if conf >= 50 else []
        out.append((name, conf, regs))
    return out

def severity(c): return "Low" if c < 40 else "Moderate" if c < 70 else "High"

@app.post("/api/scans/<int:sid>/analyze")
@auth()
def analyze(sid):
    s = run(Q["scan_image"], (sid,), one=True)
    if not s or not can_see(s): return err("Scan not found.", 404)
    syms = (request.get_json(silent=True) or {}).get("symptoms")
    if isinstance(syms, list): run(Q["set_notes"], ("|".join(str(x).replace("|", " ").strip()[:80] for x in syms if str(x).strip())[:500], sid))
    data = bytes(s["image_data"]); meta = run(Q["scan"], (sid,), one=True)
    img = Image.open(io.BytesIO(data)).convert("RGB"); w, h = img.size
    st = ImageStat.Stat(img.resize((224, 224)).convert("L"))
    pre = (f"Decoded {w}x{h} JPG; resized to 224x224; pixel values scaled to [0,1]; "
           f"mean={st.mean[0]/255:.3f}, std={st.stddev[0]/255:.3f}; channel normalisation applied.")
    aid = run(Q["add_run"], (sid, MODEL_NAME, MODEL_VERSION, pre), one=True)["analysis_id"]
    results = run_model(data); lines = []
    for name, conf, regs in results:
        pid = run(Q["add_pred"], (aid, name, conf, severity(conf)), one=True)["prediction_id"]
        lines.append(f"- {name}: {conf:.2f}% confidence, severity {severity(conf)}")
        for lobe, x, y, fw, fh in regs:
            run(Q["add_finding"], (pid, "Region of interest", lobe, f"{x},{y},{fw},{fh}",
                f"Simulated highlighted region in the {lobe.lower()}. Requires radiologist confirmation."))
            lines.append(f"    * Region of interest: {lobe}")
    top = max(results, key=lambda r: r[1])
    now = dt.datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")
    content = f"""SCANLYTIX - AI-ASSISTED CT ANALYSIS REPORT
*** SIMULATED OUTPUT: demo model, not a real diagnosis ***

Scan: #{sid} ({meta['file_name']})   Type: {meta['scan_type']}
Patient: {meta['patient_name'] or 'Not linked'}   Generated: {now}

METHOD
Model: {MODEL_NAME} v{MODEL_VERSION}
Preprocessing: {pre}

AI FINDINGS
{chr(10).join(lines)}

IMPRESSION
Highest-scoring category: {top[0]} ({top[1]:.2f}%). This is AI-generated decision support only.

NOTICE
A qualified doctor must review these findings before any clinical action. Do not make treatment decisions from this report.
"""
    run(Q["add_report"], (aid, f"CT Analysis Report - Scan #{sid}", content))
    run(Q["finish_run"], (aid,)); run(Q["scan_status"], ("analyzed", sid))
    return jsonify(analysis_id=aid), 201

# ----------------------------------------------------------------- feature 3: results, reports, review
@app.get("/api/scans/<int:sid>")
@auth()
def scan_detail(sid):
    s = run(Q["scan"], (sid,), one=True)
    if not s or not can_see(s): return err("Scan not found.", 404)
    out = dict(scan=s, run=None, predictions=[], findings=[], report=None)
    r = run(Q["last_run"], (sid,), one=True)
    if r:
        out.update(run=r, predictions=run(Q["preds"], (r["analysis_id"],)), findings=run(Q["findings"], (r["analysis_id"],)),
                   report=run(Q["run_report"], (r["analysis_id"],), one=True))
    return jsonify(out)

@app.post("/api/scans/<int:sid>/request-review")
@auth()
def request_review(sid):
    s = run(Q["scan"], (sid,), one=True)
    if not s or not can_see(s): return err("Scan not found.", 404)
    if s["scan_status"] != "analyzed": return err("Analyse the scan before requesting a review.")
    run(Q["scan_status"], ("requested", sid)); return jsonify(ok=True)

@app.delete("/api/scans/<int:sid>")
@auth()
def delete_scan(sid):
    s = run(Q["scan"], (sid,), one=True)
    if not s or g.user["user_id"] not in (s["uploaded_by_user_id"], s["patient_user_id"]): return err("Scan not found.", 404)
    run(Q["delete_scan"], (sid,)); return jsonify(ok=True)

@app.get("/api/reports")
@auth()
def reports(): return jsonify(reports=run(Q["reports"], vis()))

@app.get("/api/reports/<int:rid>/download")
@auth()
def download(rid):
    r = run(Q["report"], (rid,), one=True)
    if not r or not can_see(r): return err("Report not found.", 404)
    text = r["report_content"] + f"\nDOCTOR REVIEW STATUS: {r['review_status'].upper()}\n" + (f"Reviewer note: {r['review_note']}\n" if r["review_note"] else "")
    return Response(text, mimetype="text/plain", headers={"Content-Disposition": f"attachment; filename=ScanLytix_Report_{rid}.txt"})

@app.post("/api/reports/<int:rid>/review")
@auth(roles=CLINICIANS)
def review(rid):
    d = request.get_json(silent=True) or {}
    if d.get("status") not in ("approved", "needs_revision"): return err("Invalid review status.")
    if not run(Q["report"], (rid,), one=True): return err("Report not found.", 404)
    run(Q["review"], (d["status"], (d.get("note") or "")[:1000], g.user["user_id"], rid))
    run(Q["scan_status"], ("reported", run(Q["report"], (rid,), one=True)["scan_id"]))
    return jsonify(ok=True)

@app.errorhandler(413)
def too_big(_): return err("File too large (max 4 MB).", 413)
