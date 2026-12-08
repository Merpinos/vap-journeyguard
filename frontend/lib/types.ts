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
