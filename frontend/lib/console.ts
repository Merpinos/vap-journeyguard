/**
 * Front-desk console: types and calls for the receptionist platform pages (patients, appointments, queue,
 * escalations, analytics, live call controls), the doctor directory, and shared formatting.
 */
import { apiFetch } from "./api";
import type { LiveCall } from "./types";

// ------------------------------------------------------------------------------------------ types

export interface DirectoryPatient {
  patient_id: string;
  full_name: string;
  phone_masked: string | null;
  language: string;
  journey_id: string | null;
  journey_code: string | null;
  state: string | null;
  needs_human: boolean;
  is_synthetic: boolean;
  registered_at: string | null;
  last_activity_at: string | null;
  next_appointment: { starts_at: string; doctor_id: string } | null;
  calls: number;
}

export interface PatientCall {
  session_id: string;
  channel: string;
  started_at: string | null;
  last_activity_at: string | null;
  intent: string | null;
  language: string | null;
  turn_count: number;
  appointment: string | null;
  handoff: string | null;
  escalation: string | null;
  last_caller_line: string | null;
}

export type BookStatus = "CONFIRMED" | "PENDING" | "CANCELLED" | "NOT_BOOKED";

export interface BookEntry {
  request_id: string;
  patient_id: string;
  patient_name: string | null;
  doctor_id: string;
  slot_id: string;
  starts_at: string;
  status: BookStatus;
  kind: string;
  hospital_appointment_id: string | null;
  journey_id: string | null;
  journey_code: string | null;
  journey_state: string | null;
}

export interface BookSlot {
  slot_id: string;
  doctor_id: string;
  starts_at: string;
  status: "OPEN" | "BOOKED" | string;
}

export interface Doctor {
  doctor_id: string;
  name: string;
  department: string;
}

export interface AppointmentBook {
  start: string;
  days: number;
  doctors: Doctor[];
  slots: BookSlot[];
  appointments: BookEntry[];
  hospital_reachable: boolean;
}

export interface QueueEntry extends BookEntry {
  stage: "SEEN" | "IN_CONSULTATION" | "DUE" | "WAITING";
  position?: number;
  wait_minutes?: number;
}

export interface DoctorQueue extends Doctor {
  items: QueueEntry[];
  seen: number;
  waiting: number;
  now_serving: QueueEntry | null;
}

export interface CentreEscalation {
  escalation_id: string;
  journey_id: string;
  journey_code: string | null;
  session_id: string | null;
  patient_id: string | null;
  patient_name: string | null;
  phone_masked: string | null;
  risk_source: string;
  urgency: "EMERGENT" | "URGENT" | "UNCERTAIN" | string;
  status: string;
  concern_summary: string | null;
  triggered_at: string;
  ack_deadline_at: string | null;
  acknowledged_at: string | null;
  acknowledged_by: string | null;
  handoff_completed_at: string | null;
  resolution_note: string | null;
}

export interface NamedCount {
  name: string;
  calls: number;
}

export interface CallAnalytics {
  range: "today" | "7d" | "30d";
  total_calls: number;
  outcomes: { AI_RESOLVED: number; HANDOFF: number; EMERGENCY: number };
  ai_resolution_rate: number | null;
  human_rate: number | null;
  verified_rate: number | null;
  booking: { attempted: number; booked: number; conversion: number | null };
  response_ms: { median: number | null; p90: number | null };
  avg_duration_s: number | null;
  avg_turns: number | null;
  series: Array<{ label: string; calls: number; ai: number; person: number }>;
  hourly: Array<{ hour: number; calls: number }>;
  peak_hour: number | null;
  intents: NamedCount[];
  languages: NamedCount[];
  channels: NamedCount[];
}

export type CallAction = "takeover" | "transfer" | "escalate" | "end";

// ------------------------------------------------------------------------------------------ calls

const q = (params: Record<string, string | number | boolean | undefined | null>) => {
  const s = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== "") s.set(k, String(v));
  });
  const out = s.toString();
  return out ? `?${out}` : "";
};

export const consoleApi = {
  patients: (params: { q?: string; status?: string; limit?: number; offset?: number }) =>
    apiFetch<{ total: number; items: DirectoryPatient[] }>(`/console/patients${q(params)}`),
  patientCalls: (patientId: string) =>
    apiFetch<{ items: PatientCall[] }>(`/console/patients/${encodeURIComponent(patientId)}/calls`),
  appointments: (params: { start?: string; days?: number; doctor_id?: string }) =>
    apiFetch<AppointmentBook>(`/console/appointments${q(params)}`),
  queue: (day?: string) =>
    apiFetch<{ day: string; consult_minutes: number; queues: DoctorQueue[] }>(`/console/queue${q({ day })}`),
  escalations: (status: "open" | "all" = "open") =>
    apiFetch<{ counts: Record<string, number>; items: CentreEscalation[] }>(`/console/escalations${q({ status })}`),
  analytics: (range: "today" | "7d" | "30d", includeEvaluation = true) =>
    apiFetch<CallAnalytics>(`/console/analytics${q({ range, include_evaluation: includeEvaluation })}`),
  liveCalls: () => apiFetch<{ items: LiveCall[] }>("/voice/calls"),
  controlCall: (sessionId: string, action: CallAction) =>
    apiFetch<{ action: CallAction; caller_told: boolean; message: string; handoff_id?: string; escalation_id?: string }>(
      `/voice/calls/${encodeURIComponent(sessionId)}/control`,
      { method: "POST", body: JSON.stringify({ action }) }
    ),
  book: (journeyId: string, body: { doctor_id: string; slot_id: string; slot_start?: string }) =>
    apiFetch<{ request_id: string; status: string; message?: string }>(
      `/journeys/${journeyId}/appointments`,
      { method: "POST", body: JSON.stringify({ ...body, kind: "INITIAL" }) }
    ),
  cancel: (requestId: string) =>
    apiFetch<{ status: string }>(`/appointment-requests/${requestId}/cancel`, { method: "POST", body: "{}" }),
  activeJourney: (patientId: string) =>
    apiFetch<{ journey_id: string; journey_code: string; state: string }>(
      `/patients/${encodeURIComponent(patientId)}/journey/active`
    ),
};

// --------------------------------------------------------------------------------------- doctors

/** Doctor photos: stock portraits from Unsplash standing in for the hospital's fictional doctors. */
export interface DoctorProfile {
  photo: string | null;
  credit: string | null;
  qualification: string;
  experience: number;
  languages: string[];
  room: string;
  days: string;
}

const unsplash = (id: string, focus = "fp-x=0.5&fp-y=0.3&fp-z=1.4") =>
  `https://images.unsplash.com/${id}?w=480&h=480&fit=crop&crop=focalpoint&${focus}&auto=format&q=75`;

export const DOCTOR_PROFILES: Record<string, DoctorProfile> = {
  "DOC-200": { photo: "/images/doctor-portrait-1.webp", credit: null, qualification: "MD, DM Cardiology", experience: 14, languages: ["English", "Hindi", "Gujarati"], room: "OPD 2 · Room 204", days: "Mon–Sat" },
  "DOC-201": { photo: unsplash("photo-1659353888906-adb3e0041693", "fp-x=0.5&fp-y=0.28&fp-z=1.6"), credit: "Fotos on Unsplash", qualification: "MBBS, MD General Medicine", experience: 11, languages: ["English", "Hindi"], room: "OPD 1 · Room 102", days: "Mon–Sat" },
  "DOC-202": { photo: unsplash("photo-1645066928295-2506defde470", "fp-x=0.5&fp-y=0.2&fp-z=2.6"), credit: "Muhammad Hicham on Unsplash", qualification: "MS Orthopaedics", experience: 16, languages: ["English", "Hindi", "Malayalam"], room: "OPD 3 · Room 310", days: "Mon, Wed, Fri" },
  "DOC-203": { photo: unsplash("photo-1623854767648-e7bb8009f0db", "fp-x=0.47&fp-y=0.32&fp-z=1.2"), credit: "Siednji Leon on Unsplash", qualification: "MD Paediatrics", experience: 9, languages: ["English", "Hindi", "Tamil"], room: "Child OPD · Room 118", days: "Mon–Sat" },
  "DOC-204": { photo: null, credit: null, qualification: "MD Dermatology", experience: 8, languages: ["English", "Hindi", "Marathi"], room: "OPD 4 · Room 412", days: "Tue, Thu, Sat" },
  "DOC-205": { photo: null, credit: null, qualification: "MS ENT", experience: 10, languages: ["English", "Hindi", "Marathi"], room: "OPD 4 · Room 406", days: "Mon–Fri" },
  "DOC-206": { photo: unsplash("photo-1637059824899-a441006a6875"), credit: "vaibhav vivian on Unsplash", qualification: "DM Neurology", experience: 12, languages: ["English", "Hindi"], room: "OPD 2 · Room 216", days: "Mon, Wed, Fri" },
  "DOC-207": { photo: unsplash("photo-1770134223774-13b735e29201", "fp-x=0.5&fp-y=0.35&fp-z=1.4"), credit: "Beatriz Mendez on Unsplash", qualification: "MS Obstetrics & Gynaecology", experience: 15, languages: ["English", "Hindi"], room: "Women's OPD · Room 130", days: "Mon–Sat" },
  "DOC-208": { photo: unsplash("photo-1758691463582-11aea602cd4a"), credit: "Vitaly Gariev on Unsplash", qualification: "MS Ophthalmology", experience: 7, languages: ["English", "Hindi", "Bengali"], room: "Eye OPD · Room 140", days: "Tue–Sat" },
  "DOC-209": { photo: null, credit: null, qualification: "DM Gastroenterology", experience: 13, languages: ["English", "Hindi", "Malayalam"], room: "OPD 3 · Room 318", days: "Mon–Fri" },
};

export const FALLBACK_DOCTORS: Doctor[] = [
  { doctor_id: "DOC-200", name: "Dr. Arjun Patel", department: "Cardiology" },
  { doctor_id: "DOC-201", name: "Dr. Priya Sharma", department: "General Medicine" },
  { doctor_id: "DOC-202", name: "Dr. Rajesh Nair", department: "Orthopedics" },
  { doctor_id: "DOC-203", name: "Dr. Meera Iyer", department: "Pediatrics" },
  { doctor_id: "DOC-204", name: "Dr. Vikram Deshmukh", department: "Dermatology" },
  { doctor_id: "DOC-205", name: "Dr. Ananya Kulkarni", department: "ENT" },
  { doctor_id: "DOC-206", name: "Dr. Siddharth Verma", department: "Neurology" },
  { doctor_id: "DOC-207", name: "Dr. Kavita Joshi", department: "Gynecology" },
  { doctor_id: "DOC-208", name: "Dr. Rohan Chatterjee", department: "Ophthalmology" },
  { doctor_id: "DOC-209", name: "Dr. Deepika Menon", department: "Gastroenterology" },
];

export function doctorById(id: string | null | undefined, doctors: Doctor[] = FALLBACK_DOCTORS): Doctor | undefined {
  return doctors.find((d) => d.doctor_id === id) ?? FALLBACK_DOCTORS.find((d) => d.doctor_id === id);
}

export const PLACE_PHOTOS = {
  reception: {
    src: "https://images.unsplash.com/photo-1519494026892-80bbd2d6fd0d?w=1400&h=700&fit=crop&auto=format&q=70",
    credit: "Martha Dominguez de Gouveia on Unsplash",
  },
  corridor: {
    src: "https://images.unsplash.com/photo-1777269749032-d8d458ae594d?w=1200&h=700&fit=crop&auto=format&q=70",
    credit: "Tasha Kostyuk on Unsplash",
  },
};

// ------------------------------------------------------------------------------------ formatting

const IST = "Asia/Kolkata";

export function istTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  return new Date(iso).toLocaleTimeString("en-IN", { timeZone: IST, hour: "numeric", minute: "2-digit" });
}

export function istDate(iso: string | null | undefined, opts: Intl.DateTimeFormatOptions = { day: "numeric", month: "short" }): string {
  if (!iso) return "—";
  return new Date(iso).toLocaleDateString("en-IN", { timeZone: IST, ...opts });
}

export function istDateTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  return `${istDate(iso)}, ${istTime(iso)}`;
}

/** YYYY-MM-DD for a moment, in India time. */
export function istDay(d: Date = new Date()): string {
  return d.toLocaleDateString("en-CA", { timeZone: IST });
}

export function addDays(day: string, n: number): string {
  const d = new Date(`${day}T12:00:00+05:30`);
  d.setDate(d.getDate() + n);
  return istDay(d);
}

export function ago(iso: string | null | undefined, now: number = Date.now()): string {
  if (!iso) return "—";
  const s = Math.max(0, Math.round((now - new Date(iso).getTime()) / 1000));
  if (s < 45) return "just now";
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  return `${Math.round(s / 86400)} d ago`;
}

export function clock(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds));
  const m = Math.floor(s / 60);
  return `${m}:${String(s % 60).padStart(2, "0")}`;
}

export function initials(name: string | null | undefined): string {
  const parts = (name || "?").replace(/^Dr\.?\s+/i, "").split(/\s+/).filter(Boolean);
  return ((parts[0]?.[0] ?? "?") + (parts.length > 1 ? parts[parts.length - 1][0] : "")).toUpperCase();
}

export function pct(v: number | null | undefined, digits = 0): string {
  return v === null || v === undefined ? "—" : `${(v * 100).toFixed(digits)}%`;
}

export const LANGUAGE_LABEL: Record<string, string> = { en: "English", hi: "Hindi", hinglish: "Hinglish" };

export const STATE_LABEL: Record<string, string> = {
  REGISTERED: "Registered",
  INTAKE_STARTED: "Intake started",
  APPOINTMENT_REQUESTED: "Booking requested",
  APPOINTMENT_CONFIRMED: "Appointment confirmed",
  PENDING_VERIFICATION: "Checking with hospital",
  VISIT_COMPLETED: "Visit completed",
  REPORT_PENDING: "Report pending",
  REPORT_READY: "Report ready",
  FOLLOW_UP_DUE: "Follow-up due",
  FOLLOW_UP_BOOKED: "Follow-up booked",
  ESCALATED: "Escalated",
  HUMAN_REVIEW_REQUIRED: "Needs a person",
  INTERRUPTED: "Interrupted",
  SERVICE_UNAVAILABLE: "Hospital system down",
  CLOSED: "Closed",
};

export function stateLabel(state: string | null | undefined): string {
  if (!state) return "No journey";
  return STATE_LABEL[state] ?? state.replace(/_/g, " ").toLowerCase().replace(/^\w/, (c) => c.toUpperCase());
}
