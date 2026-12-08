-- Idempotent synthetic seed for JourneyGuard demo and verification (Section 7.2)
-- NOTE: app.mock_hospital.seed splits this file on semicolons so avoid semicolons in comments or strings.

INSERT INTO public.patients (patient_id, full_name, phone, language)
VALUES
  ('PAT-1001', 'Aarav Sharma', '0000000001', 'en'),
  ('PAT-1002', 'Priya Nair', '9876543210', 'hi'),
  ('PAT-1003', 'Rohan Kulkarni', '9876501122', 'en'),
  ('PAT-1004', 'Sneha Verma', '9876503344', 'en'),
  ('PAT-1005', 'Vikramjit Singh', '9876505566', 'en'),
  ('PAT-1006', 'Ananya Das', '9876507788', 'en')
ON CONFLICT (patient_id) DO NOTHING;

INSERT INTO journeyguard.patient_journeys (
  journey_code, patient_id, state, last_verified_state, language, is_synthetic, needs_human
)
VALUES
  ('JRN-1001', 'PAT-1001', 'REGISTERED', 'REGISTERED', 'en', TRUE, FALSE),
  ('JRN-1002', 'PAT-1002', 'REGISTERED', 'REGISTERED', 'hi', TRUE, FALSE),
  ('JRN-1003', 'PAT-1003', 'APPOINTMENT_CONFIRMED', 'APPOINTMENT_CONFIRMED', 'en', TRUE, FALSE),
  ('JRN-1004', 'PAT-1004', 'VISIT_COMPLETED', 'VISIT_COMPLETED', 'en', TRUE, FALSE),
  ('JRN-1005', 'PAT-1005', 'APPOINTMENT_CONFIRMED', 'APPOINTMENT_CONFIRMED', 'en', TRUE, FALSE),
  ('JRN-1006', 'PAT-1006', 'REGISTERED', 'REGISTERED', 'en', TRUE, FALSE)
ON CONFLICT (journey_code) DO NOTHING;

INSERT INTO mock_hospital.doctors (doctor_id, name, department)
VALUES
  ('DOC-200', 'Dr. Arjun Patel', 'Cardiology'),
  ('DOC-201', 'Dr. Priya Sharma', 'General Medicine'),
  ('DOC-202', 'Dr. Rajesh Nair', 'Orthopedics'),
  ('DOC-203', 'Dr. Meera Iyer', 'Pediatrics'),
  ('DOC-204', 'Dr. Vikram Deshmukh', 'Dermatology'),
  ('DOC-205', 'Dr. Ananya Kulkarni', 'ENT'),
  ('DOC-206', 'Dr. Siddharth Verma', 'Neurology'),
  ('DOC-207', 'Dr. Kavita Joshi', 'Gynecology'),
  ('DOC-208', 'Dr. Rohan Chatterjee', 'Ophthalmology'),
  ('DOC-209', 'Dr. Deepika Menon', 'Gastroenterology')
ON CONFLICT (doctor_id) DO UPDATE
SET name = EXCLUDED.name,
    department = EXCLUDED.department;

INSERT INTO mock_hospital.slots (slot_id, doctor_id, starts_at, status)
VALUES
  -- Cardiology: Dr. Arjun Patel (DOC-200)
  ('SLOT-200-A', 'DOC-200', '2026-12-09 10:00+05:30', 'OPEN'),
  ('SLOT-200-B', 'DOC-200', '2026-12-10 14:00+05:30', 'OPEN'),
  ('SLOT-200-C', 'DOC-200', '2026-12-09 11:30+05:30', 'OPEN'),
  ('SLOT-200-D', 'DOC-200', '2026-12-10 09:30+05:30', 'OPEN'),
  ('SLOT-200-E', 'DOC-200', '2026-12-11 16:00+05:30', 'OPEN'),
  ('SLOT-200-F1', 'DOC-200', '2026-12-16 10:00+05:30', 'OPEN'),

  -- General Medicine: Dr. Priya Sharma (DOC-201)
  ('SLOT-201-A', 'DOC-201', '2026-12-09 09:00+05:30', 'BOOKED'),
  ('SLOT-201-B', 'DOC-201', '2026-12-09 11:00+05:30', 'OPEN'),
  ('SLOT-201-C', 'DOC-201', '2026-12-09 15:00+05:30', 'OPEN'),
  ('SLOT-201-D', 'DOC-201', '2026-12-10 10:00+05:30', 'OPEN'),
  ('SLOT-201-E', 'DOC-201', '2026-12-10 16:30+05:30', 'OPEN'),
  ('SLOT-201-F', 'DOC-201', '2026-12-11 09:30+05:30', 'OPEN'),

  -- Orthopedics: Dr. Rajesh Nair (DOC-202)
  ('SLOT-202-A', 'DOC-202', '2026-12-09 09:30+05:30', 'BOOKED'),
  ('SLOT-202-B', 'DOC-202', '2026-12-09 11:30+05:30', 'OPEN'),
  ('SLOT-202-C', 'DOC-202', '2026-12-09 16:00+05:30', 'OPEN'),
  ('SLOT-202-D', 'DOC-202', '2026-12-10 10:30+05:30', 'OPEN'),
  ('SLOT-202-E', 'DOC-202', '2026-12-10 14:30+05:30', 'OPEN'),
  ('SLOT-202-F', 'DOC-202', '2026-12-11 11:00+05:30', 'OPEN'),

  -- Pediatrics: Dr. Meera Iyer (DOC-203)
  ('SLOT-203-A', 'DOC-203', '2026-12-09 09:00+05:30', 'OPEN'),
  ('SLOT-203-B', 'DOC-203', '2026-12-09 10:30+05:30', 'OPEN'),
  ('SLOT-203-C', 'DOC-203', '2026-12-09 14:00+05:30', 'OPEN'),
  ('SLOT-203-D', 'DOC-203', '2026-12-10 09:30+05:30', 'OPEN'),
  ('SLOT-203-E', 'DOC-203', '2026-12-10 15:30+05:30', 'OPEN'),
  ('SLOT-203-F', 'DOC-203', '2026-12-11 10:00+05:30', 'OPEN'),

  -- Dermatology: Dr. Vikram Deshmukh (DOC-204)
  ('SLOT-204-A', 'DOC-204', '2026-12-09 10:00+05:30', 'OPEN'),
  ('SLOT-204-B', 'DOC-204', '2026-12-09 12:00+05:30', 'OPEN'),
  ('SLOT-204-C', 'DOC-204', '2026-12-09 16:30+05:30', 'OPEN'),
  ('SLOT-204-D', 'DOC-204', '2026-12-10 11:00+05:30', 'OPEN'),
  ('SLOT-204-E', 'DOC-204', '2026-12-10 15:00+05:30', 'OPEN'),
  ('SLOT-204-F', 'DOC-204', '2026-12-11 10:30+05:30', 'OPEN'),

  -- ENT: Dr. Ananya Kulkarni (DOC-205)
  ('SLOT-205-A', 'DOC-205', '2026-12-09 09:30+05:30', 'OPEN'),
  ('SLOT-205-B', 'DOC-205', '2026-12-09 11:00+05:30', 'OPEN'),
  ('SLOT-205-C', 'DOC-205', '2026-12-09 15:30+05:30', 'OPEN'),
  ('SLOT-205-D', 'DOC-205', '2026-12-10 10:00+05:30', 'OPEN'),
  ('SLOT-205-E', 'DOC-205', '2026-12-10 14:00+05:30', 'OPEN'),
  ('SLOT-205-F', 'DOC-205', '2026-12-11 11:30+05:30', 'OPEN'),

  -- Neurology: Dr. Siddharth Verma (DOC-206)
  ('SLOT-206-A', 'DOC-206', '2026-12-09 10:30+05:30', 'OPEN'),
  ('SLOT-206-B', 'DOC-206', '2026-12-09 14:30+05:30', 'OPEN'),
  ('SLOT-206-C', 'DOC-206', '2026-12-10 09:30+05:30', 'OPEN'),
  ('SLOT-206-D', 'DOC-206', '2026-12-10 11:30+05:30', 'OPEN'),
  ('SLOT-206-E', 'DOC-206', '2026-12-10 16:00+05:30', 'OPEN'),
  ('SLOT-206-F', 'DOC-206', '2026-12-11 10:00+05:30', 'OPEN'),

  -- Gynecology: Dr. Kavita Joshi (DOC-207)
  ('SLOT-207-A', 'DOC-207', '2026-12-09 09:00+05:30', 'OPEN'),
  ('SLOT-207-B', 'DOC-207', '2026-12-09 11:30+05:30', 'OPEN'),
  ('SLOT-207-C', 'DOC-207', '2026-12-09 15:00+05:30', 'OPEN'),
  ('SLOT-207-D', 'DOC-207', '2026-12-10 10:30+05:30', 'OPEN'),
  ('SLOT-207-E', 'DOC-207', '2026-12-10 14:30+05:30', 'OPEN'),
  ('SLOT-207-F', 'DOC-207', '2026-12-11 09:30+05:30', 'OPEN'),

  -- Ophthalmology: Dr. Rohan Chatterjee (DOC-208)
  ('SLOT-208-A', 'DOC-208', '2026-12-09 10:00+05:30', 'OPEN'),
  ('SLOT-208-B', 'DOC-208', '2026-12-09 12:30+05:30', 'OPEN'),
  ('SLOT-208-C', 'DOC-208', '2026-12-09 16:00+05:30', 'OPEN'),
  ('SLOT-208-D', 'DOC-208', '2026-12-10 09:00+05:30', 'OPEN'),
  ('SLOT-208-E', 'DOC-208', '2026-12-10 14:00+05:30', 'OPEN'),
  ('SLOT-208-F', 'DOC-208', '2026-12-11 11:00+05:30', 'OPEN'),

  -- Gastroenterology: Dr. Deepika Menon (DOC-209)
  ('SLOT-209-A', 'DOC-209', '2026-12-09 09:30+05:30', 'OPEN'),
  ('SLOT-209-B', 'DOC-209', '2026-12-09 11:30+05:30', 'OPEN'),
  ('SLOT-209-C', 'DOC-209', '2026-12-09 15:30+05:30', 'OPEN'),
  ('SLOT-209-D', 'DOC-209', '2026-12-10 10:00+05:30', 'OPEN'),
  ('SLOT-209-E', 'DOC-209', '2026-12-10 15:00+05:30', 'OPEN'),
  ('SLOT-209-F', 'DOC-209', '2026-12-11 10:30+05:30', 'OPEN')
ON CONFLICT (slot_id) DO NOTHING;

INSERT INTO mock_hospital.appointments (appointment_id, client_ref, patient_id, doctor_id, slot_id, status)
VALUES
  ('APT-SEED-1003', 'seed:JRN-1003:INITIAL:SLOT-202-A', 'PAT-1003', 'DOC-202', 'SLOT-202-A', 'CONFIRMED'),
  ('APT-SEED-1005', 'seed:JRN-1005:INITIAL:SLOT-201-A', 'PAT-1005', 'DOC-201', 'SLOT-201-A', 'CONFIRMED')
ON CONFLICT (appointment_id) DO NOTHING;

INSERT INTO journeyguard.appointment_requests (
  journey_id, patient_id, kind, doctor_id, slot_id, slot_start, hospital_appointment_id,
  status, verified, verification_source, idempotency_key, verified_at
)
SELECT j.journey_id, 'PAT-1003', 'INITIAL', 'DOC-202', 'SLOT-202-A', '2026-12-09 09:30+05:30',
       'APT-SEED-1003', 'CONFIRMED', TRUE, 'HOSPITAL_API', 'seed:JRN-1003:INITIAL:SLOT-202-A', now()
FROM journeyguard.patient_journeys j
WHERE j.journey_code = 'JRN-1003'
ON CONFLICT (idempotency_key) DO NOTHING;

INSERT INTO journeyguard.appointment_requests (
  journey_id, patient_id, kind, doctor_id, slot_id, slot_start, hospital_appointment_id,
  status, verified, verification_source, idempotency_key, verified_at
)
SELECT j.journey_id, 'PAT-1005', 'INITIAL', 'DOC-201', 'SLOT-201-A', '2026-12-09 09:00+05:30',
       'APT-SEED-1005', 'CONFIRMED', TRUE, 'HOSPITAL_API', 'seed:JRN-1005:INITIAL:SLOT-201-A', now()
FROM journeyguard.patient_journeys j
WHERE j.journey_code = 'JRN-1005'
ON CONFLICT (idempotency_key) DO NOTHING;

INSERT INTO mock_hospital.lab_reports (report_id, patient_id, test_name, status, ready_at)
VALUES
  ('LAB-3001', 'PAT-1001', 'CBC', 'PENDING', NULL),
  ('LAB-3002', 'PAT-1002', 'Thyroid Profile (TSH)', 'READY', '2026-12-08 11:30+05:30'),
  ('LAB-3003', 'PAT-1003', 'Lipid Profile', 'READY', '2026-12-08 12:15+05:30'),
  ('LAB-3004', 'PAT-1004', 'Dengue NS1 Antigen', 'PENDING', NULL),
  ('LAB-3005', 'PAT-1005', 'HbA1c Glycated Hemoglobin', 'READY', '2026-12-08 10:45+05:30'),
  ('LAB-3006', 'PAT-1006', 'Vitamin D and B12 Panel', 'PENDING', NULL)
ON CONFLICT (report_id) DO NOTHING;

INSERT INTO mock_hospital.fault_config (service)
VALUES ('appointments'), ('lab')
ON CONFLICT (service) DO NOTHING;
