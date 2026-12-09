import type {
  AuditEventItem,
  AutoRunAllResponse,
  DbSnapshot,
  EscalationItem,
  HospitalSlotItem,
  JourneySummary,
  LiveCall,
  OverviewData,
  PassportData,
  PatientDbRecord,
  PatientDirectoryItem,
  RecoveryLogItem,
  SimulationRun,
  SimulationScenario,
  StaffHandoff,
  TaskItem,
  VoiceStatus,
  VoiceTurnResponse,
} from "./types";

export const API_BASE =
  process.env.NEXT_PUBLIC_API_BASE || "http://localhost:8000/api/jg/v1";

export const WS_BASE =
  process.env.NEXT_PUBLIC_WS_BASE || "ws://localhost:8000";

const cachedDemoTokens = new Map<string, string>();
const inFlightTokenRequests = new Map<string, Promise<string>>();
// Refresh a little before the server-side expiry so long-running dashboards never hit 401s.
const TOKEN_REFRESH_MARGIN_S = 60;

function tokenExpiresSoon(token: string): boolean {
  try {
    const payload = JSON.parse(atob(token.split(".")[1].replace(/-/g, "+").replace(/_/g, "/"))) as {
      exp?: number;
    };
    return typeof payload.exp === "number" && payload.exp - Date.now() / 1000 < TOKEN_REFRESH_MARGIN_S;
  } catch {
    return false;
  }
}

export function setDemoToken(token: string | null, role: string = "staff"): void {
  if (token === null) {
    cachedDemoTokens.delete(role);
  } else {
    cachedDemoTokens.set(role, token);
  }
}

export function clearDemoTokens(): void {
  cachedDemoTokens.clear();
}

async function requestDemoToken(role: string): Promise<string> {
  const res = await fetch(`${API_BASE}/auth/dev-token`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ role, sub: `ui-${role}`, patient_id: "PAT-1001", identity_verified: true }),
  });
  if (!res.ok) {
    throw new Error(`Unable to obtain dev auth token (${res.status})`);
  }
  const data = (await res.json()) as { token: string };
  cachedDemoTokens.set(role, data.token);
  return data.token;
}

export async function ensureDemoToken(role: string = "staff"): Promise<string> {
  const existing = cachedDemoTokens.get(role);
  if (existing && !tokenExpiresSoon(existing)) {
    return existing;
  }
  // Share one token request between all components that ask at the same moment.
  let pending = inFlightTokenRequests.get(role);
  if (!pending) {
    pending = requestDemoToken(role).finally(() => inFlightTokenRequests.delete(role));
    inFlightTokenRequests.set(role, pending);
  }
  return pending;
}

export async function apiFetch<T>(
  path: string,
  init: RequestInit = {},
  role: string = "staff"
): Promise<T> {
  const send = async (token: string) =>
    fetch(`${API_BASE}${path}`, {
      ...init,
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${token}`,
        ...(init.headers || {}),
      },
    });
  let res = await send(await ensureDemoToken(role));
  if (res.status === 401) {
    // Token expired or the server's signing secret changed: get a fresh one and retry once.
    cachedDemoTokens.delete(role);
    res = await send(await ensureDemoToken(role));
  }
  if (!res.ok) {
    let message = `Request failed (${res.status})`;
    try {
      const errBody = await res.json();
      if (errBody?.error?.message) {
        message = `${errBody.error.code}: ${errBody.error.message}`;
      }
    } catch {
      // keep status fallback
    }
    throw new Error(message);
  }
  if (res.status === 204) {
    return undefined as T;
  }
  return (await res.json()) as T;
}

export const jgApi = {
  listJourneys: (params = "") =>
    apiFetch<{ items: JourneySummary[] }>(`/journeys${params}`),
  listScenarios: () =>
    apiFetch<{ items: SimulationScenario[] }>("/simulation/scenarios", {}, "judge"),
  createRun: (scenario_code: string, journey_id: string, channel: "SCRIPTED" | "VOICE" = "SCRIPTED") =>
    apiFetch<SimulationRun>(
      "/simulation/runs",
      {
        method: "POST",
        body: JSON.stringify({ scenario_code, journey_id, channel }),
      },
      "judge"
    ),
  getRun: (runId: string) =>
    apiFetch<SimulationRun>(`/simulation/runs/${runId}`, {}, "judge"),
  injectFault: (runId: string, fault_type: string, params: Record<string, unknown> = {}) =>
    apiFetch<{ fault_id: string; fault_type: string }>(
      `/simulation/runs/${runId}/faults`,
      { method: "POST", body: JSON.stringify({ fault_type, params }) },
      "judge"
    ),
  removeFault: (runId: string, faultId: string) =>
    apiFetch<void>(`/simulation/runs/${runId}/faults/${faultId}`, { method: "DELETE" }, "judge"),
  runAction: (runId: string, action: string, payload: Record<string, unknown> = {}) =>
    apiFetch<Record<string, unknown>>(
      `/simulation/runs/${runId}/actions/${action}`,
      { method: "POST", body: JSON.stringify({ payload }) },
      "judge"
    ),
  resetRun: (runId: string) =>
    apiFetch<{ new_journey_id: string; new_journey_code: string }>(
      `/simulation/runs/${runId}/reset`,
      { method: "POST" },
      "judge"
    ),
  autoRunScenario: (scenario_code: string) =>
    apiFetch<SimulationRun & { journey_code?: string }>(
      "/simulation/auto-run",
      { method: "POST", body: JSON.stringify({ scenario_code }) },
      "judge"
    ),
  autoRunAllScenarios: () =>
    apiFetch<AutoRunAllResponse>("/simulation/auto-run-all", { method: "POST" }, "judge"),
  getDbSnapshot: (runId: string) =>
    apiFetch<DbSnapshot>(`/simulation/runs/${runId}/db-snapshot`, {}, "judge"),
  getPassportByCode: (journeyCode: string, role: "patient" | "staff" = "patient") =>
    apiFetch<PassportData>(`/journeys/by-code/${encodeURIComponent(journeyCode)}/passport`, {}, role),
  getPassport: (journeyId: string, role: "patient" | "staff" = "patient") =>
    apiFetch<PassportData>(`/journeys/${journeyId}/passport`, {}, role),
  getOverview: () =>
    apiFetch<OverviewData>("/dashboard/overview", {}, "staff"),
  listRecoveryLogs: (params = "") =>
    apiFetch<{ items: RecoveryLogItem[] }>(`/recovery-logs${params}`, {}, "staff"),
  exportRecoveryLogsCsv: async (params = ""): Promise<string> => {
    const token = await ensureDemoToken("staff");
    const res = await fetch(`${API_BASE}/recovery-logs/export${params}`, {
      headers: { Authorization: `Bearer ${token}` },
    });
    if (!res.ok) {
      throw new Error(`CSV export failed (${res.status})`);
    }
    return await res.text();
  },
  listLiveCalls: () => apiFetch<{ items: LiveCall[] }>("/voice/calls", {}, "staff"),
  listHandoffs: () => apiFetch<{ items: StaffHandoff[] }>("/handoffs", {}, "staff"),
  /** One test push to the desk phone (ntfy), to check the set-up. */
  testDeskPhone: () =>
    apiFetch<{ enabled: boolean; sent: boolean; message: string }>("/desk-alerts/test", { method: "POST" }, "staff"),
  resolveHandoff: (handoffId: string, note: string) =>
    apiFetch<{ task_id: string; status: string }>(
      `/tasks/${handoffId}`,
      { method: "PATCH", body: JSON.stringify({ action: "RESOLVE", note }) },
      "staff"
    ),
  /** Demo only: the mock hospital lab releases a report (stands in for the real lab system). */
  releaseMockLabReport: async (reportId: string): Promise<void> => {
    const res = await fetch(`${API_BASE.replace(/\/api\/jg\/v1$/, "")}/mock-hospital/v1/admin/release-report`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ report_id: reportId }),
    });
    if (!res.ok) throw new Error(`Lab release failed (${res.status})`);
  },
  listEscalations: (status = "") =>
    apiFetch<{ items: EscalationItem[] }>(
      `/escalations${status ? `?status=${encodeURIComponent(status)}` : ""}`,
      {},
      "staff"
    ),
  acknowledgeEscalation: (escalationId: string) =>
    apiFetch<{ escalation_id: string; status: string }>(
      `/escalations/${escalationId}/acknowledge`,
      { method: "POST" },
      "staff"
    ),
  handoffComplete: (escalationId: string, method: "DASHBOARD" | "PHONE" = "DASHBOARD") =>
    apiFetch<{ escalation_id: string; status: string }>(
      `/escalations/${escalationId}/handoff-complete`,
      { method: "POST", body: JSON.stringify({ method }) },
      "staff"
    ),
  resolveEscalation: (
    escalationId: string,
    resolution: "RESUME" | "CLOSE" | "CANCEL_JOURNEY",
    note: string
  ) =>
    apiFetch<{ escalation_id: string; status: string }>(
      `/escalations/${escalationId}/resolve`,
      { method: "POST", body: JSON.stringify({ resolution, note }) },
      "staff"
    ),
  listEvents: (journeyId: string, limit = 50) =>
    apiFetch<{ items: AuditEventItem[] }>(`/journeys/${journeyId}/events?limit=${limit}`, {}, "staff"),
  listTasks: (journeyId: string) =>
    apiFetch<{ items: TaskItem[] }>(`/journeys/${journeyId}/tasks`, {}, "staff"),
  patchTask: (taskId: string, action: "CANCEL" | "RESOLVE" | "RETRY_NOW", note = "") =>
    apiFetch<{ task_id: string; status: string; attempts: number }>(
      `/tasks/${taskId}`,
      { method: "PATCH", body: JSON.stringify({ action, note }) },
      "staff"
    ),
  takeoverJourney: (journeyId: string, note = "Staff took over journey") =>
    apiFetch<{ journey_id: string; needs_human: boolean; state: string }>(
      `/journeys/${journeyId}/takeover`,
      { method: "POST", body: JSON.stringify({ note }) },
      "staff"
    ),
  getVoiceStatus: () =>
    apiFetch<VoiceStatus>("/voice/status", {}, "staff"),
  sendVoiceTurn: (body: {
    utterance?: string;
    audio_wav_b64?: string;
    patient_id?: string;
    journey_id?: string;
    session_id?: string;
    language_hint?: "en" | "hi" | "hinglish";
    synthesize_audio?: boolean;
  }) =>
    apiFetch<VoiceTurnResponse>(
      "/voice/turn",
      { method: "POST", body: JSON.stringify(body) },
      "staff"
    ),
  listPatients: () => apiFetch<{ items: PatientDirectoryItem[] }>("/patients", {}, "staff"),
  getPatientRecord: (patientId: string) =>
    apiFetch<PatientDbRecord>(`/patients/${encodeURIComponent(patientId)}/record`, {}, "staff"),
  listSlots: (params?: { department?: string; only_open?: boolean }) => {
    const qs = new URLSearchParams();
    if (params?.department) qs.set("department", params.department);
    if (params?.only_open) qs.set("only_open", "true");
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return apiFetch<{ slots: HospitalSlotItem[] }>(`/slots${suffix}`, {}, "staff");
  },
};
