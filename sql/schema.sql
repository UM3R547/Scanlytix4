-- Run in Supabase SQL Editor (PostgreSQL). The API also creates these automatically on first request.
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
  ('patient','Uploads and views own scans'),('doctor','Reviews AI reports'),('radiologist','Reviews AI reports')
ON CONFLICT (role_name) DO NOTHING;

-- Security: block Supabase's public (anon) API from reading these tables.
-- The Flask backend connects with the database owner role, which is not affected.
ALTER TABLE roles ENABLE ROW LEVEL SECURITY;
ALTER TABLE users ENABLE ROW LEVEL SECURITY;
ALTER TABLE scans ENABLE ROW LEVEL SECURITY;
ALTER TABLE analysis_runs ENABLE ROW LEVEL SECURITY;
ALTER TABLE predictions ENABLE ROW LEVEL SECURITY;
ALTER TABLE findings ENABLE ROW LEVEL SECURITY;
ALTER TABLE reports ENABLE ROW LEVEL SECURITY;
