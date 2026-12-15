# ScanLytix – See Beyond Scans
React (Vite) + Flask API (`api/index.py`) + PostgreSQL on Supabase, deployed on Vercel.

## Features
1. **Access & upload** – real registration/login (Patient, Student, Doctor, Radiologist), JPG upload with validation, scan history.
2. **AI analysis** – Pillow preprocessing, nodule / infection / inflammation scores with confidence. `run_model()` in `api/index.py` is a clearly-labelled **simulation**; replace it with your trained model.
3. **Results & reports** – results view, structured report, review requests, doctor/radiologist approval, report page with PDF print.

## Deploy
1. Supabase: run `sql/schema.sql` in the SQL Editor (already done if tables exist).
2. Vercel env vars: `DATABASE_URL` (Supabase Transaction pooler URI) and `SECRET_KEY` (long random string).
3. Push to GitHub, Vercel builds automatically (`vercel.json` routes `/api/*` to Flask).

## Local
```bash
pip install -r requirements.txt && flask --app api/index run --port 5000   # SQLite when DATABASE_URL is unset
npm install && npm run dev
```
