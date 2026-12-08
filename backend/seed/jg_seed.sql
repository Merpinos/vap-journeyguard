-- Idempotent synthetic seed for JourneyGuard demo & verification (Section 7.2)
INSERT INTO public.patients (patient_id, full_name, phone, language)
VALUES ('PAT-1001', 'Aarav Sharma', '0000000001', 'en')
ON CONFLICT (patient_id) DO NOTHING;

INSERT INTO journeyguard.patient_journeys (
  journey_code, patient_id, state, last_verified_state, language, is_synthetic, needs_human
)
VALUES ('JRN-1001', 'PAT-1001', 'REGISTERED', 'REGISTERED', 'en', TRUE, FALSE)
ON CONFLICT (journey_code) DO NOTHING;

INSERT INTO mock_hospital.doctors (doctor_id, name, department)
VALUES ('DOC-200', 'Dr. A. Patel', 'Cardiology')
ON CONFLICT (doctor_id) DO NOTHING;

INSERT INTO mock_hospital.slots (slot_id, doctor_id, starts_at, status)
VALUES
  ('SLOT-200-A', 'DOC-200', '2026-12-09 10:00+05:30', 'OPEN'),
  ('SLOT-200-B', 'DOC-200', '2026-12-10 14:00+05:30', 'OPEN'),
  ('SLOT-200-F1', 'DOC-200', '2026-12-16 10:00+05:30', 'OPEN')
ON CONFLICT (slot_id) DO NOTHING;

INSERT INTO mock_hospital.lab_reports (report_id, patient_id, test_name, status, ready_at)
VALUES ('LAB-3001', 'PAT-1001', 'CBC', 'PENDING', NULL)
ON CONFLICT (report_id) DO NOTHING;

INSERT INTO mock_hospital.fault_config (service)
VALUES ('appointments'), ('lab')
ON CONFLICT (service) DO NOTHING;
