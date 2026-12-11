export type JourneyState =
  | "NEW"
  | "REGISTERED"
  | "APPOINTMENT_REQUESTED"
  | "APPOINTMENT_PROCESSING"
  | "APPOINTMENT_CONFIRMED"
  | "VISIT_COMPLETED"
  | "REPORT_PENDING"
  | "REPORT_READY"
  | "FOLLOW_UP_PENDING"
  | "FOLLOW_UP_SCHEDULED"
  | "INTERRUPTED"
  | "PENDING_VERIFICATION"
  | "RECOVERY_IN_PROGRESS"
  | "RECOVERED"
  | "SERVICE_UNAVAILABLE"
  | "ESCALATED"
  | "HUMAN_REVIEW_REQUIRED"
  | "CANCELLED";

export interface JourneySummary {
  journey_id: string;
  journey_code: string;
  patient_id: string;
  state: JourneyState;
  last_verified_state: string;
  resume_state: string | null;
  version: number;
  language: string;
  is_synthetic: boolean;
  needs_human: boolean;
  opened_at: string;
  updated_at: string;
}

export interface SimulationScenario {
  code: "CALL_DROP" | "DUPLICATE_REQUEST" | "API_FAILURE" | "REPORT_DELAY" | "EMERGENCY";
  title: string;
  description: string;
  default_slot_id: string;
  default_doctor_id: string;
  default_report_id: string;
}

export interface SimulationAssertion {
  id: string;
  label: string;
  passed: boolean;
  detail: string;
}

export interface SimulationRun {
  run_id: string;
  scenario_code: SimulationScenario["code"];
  journey_id: string;
  status: string;
  faults_active: Array<{ fault_id: string; fault_type: string; active: boolean }>;
  assertions: SimulationAssertion[];
  outcome: string | null;
  started_by: string;
  started_at: string;
  finished_at: string | null;
  is_synthetic: boolean;
}

export interface DbSnapshot {
  journey: {
    journey_id: string;
    journey_code: string;
    patient_id: string;
    state: string;
    last_verified_state: string;
    resume_state: string | null;
    needs_human: boolean;
    version: number;
    is_synthetic: boolean;
  };
  requests: Array<{
    request_id: string;
    kind: string;
    doctor_id: string;
    slot_id: string;
    status: string;
    verified: boolean;
    hospital_appointment_id: string | null;
    verification_source: string | null;
    attempt_count: number;
    last_error_code: string | null;
  }>;
  hospital: {
    appointments: Array<{
      appointment_id: string;
      client_ref: string;
      slot_id: string;
      status: string;
    }>;
    request_log: Array<{
      id: number;
      service: string;
      method: string;
      http_status: number | null;
      outcome: string;
      matched_run: boolean;
    }>;
  };
  tasks: Array<{
    task_id: string;
    task_type: string;
    status: string;
    depends_on_type: string;
    depends_on_ref: string | null;
    attempts: number;
    last_error: string | null;
  }>;
  escalations: Array<{
    escalation_id: string;
    urgency: string;
    risk_source: string;
    status: string;
    concern_summary: string | null;
    triggered_at: string;
  }>;
  recovery_logs: Array<{
    recovery_id: string;
    failure_type: string;
    recovery_action: string;
    outcome: string;
  }>;
  events: Array<{
    seq: number;
    event_type: string;
    from_state: string | null;
    to_state: string | null;
    actor_type: string;
    source: string;
    created_at: string;
  }>;
}

export interface PassportStep {
  id: "registered" | "appointment" | "visit" | "report" | "followup";
  label: string;
  status: "done" | "active" | "waiting" | "attention";
}

export interface PassportTechnicalDetails {
  state: string;
  last_verified_state: string;
  needs_human: boolean;
  events: Array<{
    seq: number;
    event_type: string;
    from: string | null;
    to: string | null;
    ts: string;
  }>;
}

export interface PassportData {
  journey_id: string;
  journey_code: string;
  language: string;
  patient_first_name: string;
  status_label: string;
  status_tone: "success" | "info" | "warning" | "danger" | "muted";
  truth_level: "VERIFIED" | "RECORDED" | "CLAIMED";
  what_happens_next: string;
  steps: PassportStep[];
  completed: string[];
  pending: string[];
  appointment: {
    doctor: string;
    department: string;
    when: string;
    reference: string;
  } | null;
  report: {
    test: string;
    status: string;
  } | null;
  next_followup: {
    title: string;
    status: string;
    note: string;
  } | null;
  recovery_notes: string[];
  technical_details?: PassportTechnicalDetails;
}

export interface OverviewData {
  kpis: {
    active_journeys: number;
    recovered_today: number;
    pending_actions: number;
    failed_operations_open: number;
    escalation_alerts_open: number;
  };
  needs_attention: Array<{
    journey_id: string;
    journey_code: string;
    patient_id: string;
    state: string;
    needs_human: boolean;
    updated_at: string;
  }>;
  recent_activity: Array<{
    event_id: number;
    journey_id: string;
    seq: number;
    event_type: string;
    from_state: string | null;
    to_state: string | null;
    actor_type: string;
    created_at: string;
  }>;
}

export interface RecoveryLogItem {
  recovery_id: string;
  journey_id: string;
  failure_type: string;
  detected_at: string;
  detected_by: string;
  recovery_action: string;
  outcome: string;
  resolved_at: string | null;
  staff_intervention: boolean;
  staff_user_id: string | null;
  details: Record<string, unknown>;
  simulation_run_id: string | null;
}

export interface EscalationItem {
  escalation_id: string;
  journey_id: string;
  risk_source: string;
  urgency: string;
  status: string;
  concern_summary: string | null;
  unfinished_request: string | Record<string, unknown> | null;
  triggered_at: string;
  ack_deadline_at: string | null;
  acknowledged_by: string | null;
}

export interface TaskItem {
  task_id: string;
  journey_id: string;
  task_type: string;
  status: string;
  depends_on_type: string;
  depends_on_ref: string | null;
  attempts: number;
  last_error: string | null;
  created_at?: string;
}

export interface AuditEventItem {
  event_id: number;
  seq: number;
  event_type: string;
  from_state: string | null;
  to_state: string | null;
  actor_type: string;
  source: string;
  payload: Record<string, unknown>;
  created_at: string;
}

export interface VoiceStatus {
  speech_configured: boolean;
  llm_configured: boolean;
  stt_provider: string;
  tts_provider: string;
  voice_id: string;
  stt_language: string;
  llm_model: string;
  embedding_model: string;
}

export interface VoiceTurnResponse {
  session_id: string;
  transcript: string;
  reply_text: string;
  audio_wav_b64: string | null;
  language_detected: string;
  journey_id: string | null;
  journey_code: string | null;
  patient_id: string | null;
  journey_state: string;
  tool_calls: Array<{ name: string; args?: Record<string, unknown>; result: Record<string, unknown> }>;
  grounded_sources: Array<{ doc_id: string; title: string; score?: number }>;
  safety_trigger: { category: string; matched_rule: string | null; must_escalate: boolean } | null;
  ai_boundary: { ai_components: string[]; deterministic_components: string[] };
  latencies_ms: Record<string, number>;
}

export interface AutoRunAllResponse {
  all_passed: boolean;
  runs: Array<SimulationRun & { journey_code?: string }>;
}

export interface HospitalSlotItem {
  slot_id: string;
  doctor_id: string;
  doctor_name: string;
  department: string;
  starts_at: string;
  display_time_ist?: string;
  time_12h?: string;
  time_24h?: string;
  date_ist?: string;
  status: "OPEN" | "BOOKED" | string;
}

export interface PatientDirectoryItem {
  patient_id: string;
  full_name: string;
  phone: string | null;
  language: string;
  journey_id: string | null;
  journey_code: string | null;
  state: string | null;
  needs_human: boolean;
  is_synthetic: boolean;
}

export interface PatientDbRecord {
  patient: {
    patient_id: string;
    full_name: string;
    phone: string | null;
    language: string;
  };
  journey: JourneySummary | null;
  all_journeys: JourneySummary[];
  appointment_requests: Array<{
    request_id: string;
    kind: string;
    doctor_id: string;
    doctor_name?: string | null;
    department?: string | null;
    slot_id: string;
    display_time_ist?: string | null;
    status: string;
    verified: boolean;
    hospital_appointment_id: string | null;
    verification_source: string | null;
    created_at: string;
  }>;
  checkpoints: Array<{
    checkpoint_id: string;
    seq: number;
    kind: string;
    state: string;
    verified: boolean;
    data: Record<string, unknown>;
    created_at: string;
  }>;
  intake?: PatientIntake | null;
  lab_reports: Array<{
    report_id?: string;
    link_id?: string;
    hospital_report_id?: string;
    test_name: string;
    status: string;
    ready_at: string | null;
  }>;
  hospital_appointments: Array<{
    appointment_id: string;
    doctor_id: string;
    doctor_name: string;
    department: string;
    slot_id: string;
    status: string;
    created_at: string;
  }>;
  storage_tables: Record<string, string>;
}

export interface LiveCallTurn {
  at: string;
  caller: string;
  reply: string;
  tools: Array<{ name: string; outcome: string }>;
  sources: string[];
  safety: string | null;
  latency_ms: number;
}

export interface LiveCall {
  session_id: string;
  status: "ACTIVE" | "ENDED";
  started_at: string;
  last_activity_at: string;
  caller_name: string | null;
  identity_verified: boolean;
  language: string | null;
  intent: string | null;
  journey_id: string | null;
  journey_code: string | null;
  journey_state: string | null;
  extracted: {
    department?: string;
    doctor?: string;
    preferred_time?: string;
    appointment?: string;
    recalled?: string;
    intake?: Record<string, string>;
  };
  escalation: { reason: string; at: string; source: "safety_rule" | "agent" | "staff" } | null;
  handoff?: { reason: string; summary: string; at: string; handoff_id: string } | null;
  patient_id?: string | null;
  ended_at?: string | null;
  staff_actions?: Array<{ action: "takeover" | "transfer" | "escalate" | "end"; by: string; at: string }>;
  turn_count: number;
  turns: LiveCallTurn[];
  notifications: Array<{ channel: string; to: string; text: string; at: string; status: string }>;
}

export interface StaffHandoff {
  handoff_id: string;
  journey_id: string;
  journey_code: string;
  caller_name: string | null;
  reason: "CALLER_REQUEST" | "CALLER_UPSET" | "CALLER_CONFUSED" | "AGENT_CANNOT_HELP" | "VERIFICATION_FAILED";
  summary: string | null;
  unfinished_request: Record<string, string> | null;
  /** Where the desk calls the caller back: typed on the web call page, the phone line's caller ID, or on file. */
  callback_phone: string | null;
  /** Whether the desk phone (ntfy push) was alerted about this caller. */
  desk_alert: { status: "SENT" | "FAILED"; at: string } | null;
  status: string;
  requested_at: string;
  waiting_s: number;
}

export interface PatientIntake {
  fields: Partial<Record<"visit_reason" | "existing_conditions" | "allergies" | "current_medications" | "insurance" | "assistance_needs", string>>;
  source: string | null;
  updated_at: string;
}
