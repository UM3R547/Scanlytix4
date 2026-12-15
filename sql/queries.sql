-- Reference copy of the queries used by api/index.py (the live ones are in the Q dictionary there).
-- Register / login
SELECT u.user_id,u.full_name,u.email,u.password_hash,r.role_name FROM users u JOIN roles r ON r.role_id=u.role_id WHERE u.email=:email;
INSERT INTO users(role_id,full_name,email,password_hash) VALUES((SELECT role_id FROM roles WHERE role_name=:role),:name,:email,:hash) RETURNING user_id;
-- Upload + history (patients see only their scans; doctors/radiologists see all)
INSERT INTO scans(uploaded_by_user_id,patient_user_id,file_name,file_format,file_size,image_data,scan_type,notes) VALUES(:uid,:patient,:fname,'JPG',:size,:bytes,'Chest CT',:notes) RETURNING scan_id;
SELECT s.scan_id,s.file_name,s.upload_date,s.scan_status FROM scans s WHERE (:is_clinician=1 OR s.uploaded_by_user_id=:uid OR s.patient_user_id=:uid) ORDER BY s.upload_date DESC;
-- Analysis
INSERT INTO analysis_runs(scan_id,model_name,model_version,analysis_status,preprocessing) VALUES(:sid,:model,:ver,'running',:pre) RETURNING analysis_id;
INSERT INTO predictions(analysis_id,disease_name,confidence_score,severity_level) VALUES(:aid,:disease,:conf,:sev) RETURNING prediction_id;
INSERT INTO findings(prediction_id,finding_type,location_description,image_region,finding_description) VALUES(:pid,:type,:loc,:region,:desc);
-- Results + reports + review
SELECT * FROM predictions WHERE analysis_id=:aid ORDER BY confidence_score DESC;
INSERT INTO reports(analysis_id,report_title,report_content) VALUES(:aid,:title,:content) RETURNING report_id;
UPDATE reports SET review_status=:status,review_note=:note,reviewed_by_user_id=:uid,reviewed_at=CURRENT_TIMESTAMP WHERE report_id=:rid;
