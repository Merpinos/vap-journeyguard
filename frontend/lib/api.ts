import type { DbSnapshot, JourneySummary, SimulationRun, SimulationScenario } from "./types";

export const API_BASE =
  process.env.NEXT_PUBLIC_API_BASE || "http://localhost:8000/api/jg/v1";

export const WS_BASE =
  process.env.NEXT_PUBLIC_WS_BASE || "ws://localhost:8000";

let cachedDemoToken: string | null = null;

export function setDemoToken(token: string | null): void {
  cachedDemoToken = token;
}

export async function ensureDemoToken(role: string = "staff"): Promise<string> {
  if (cachedDemoToken) {
    return cachedDemoToken;
  }
  const res = await fetch(`${API_BASE}/auth/dev-token`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ role, sub: `ui-${role}`, patient_id: "PAT-1001", identity_verified: true }),
  });
  if (!res.ok) {
    throw new Error(`Unable to obtain dev auth token (${res.status})`);
  }
  const data = (await res.json()) as { token: string };
  cachedDemoToken = data.token;
  return data.token;
}

export async function apiFetch<T>(
  path: string,
  init: RequestInit = {},
  role: string = "staff"
): Promise<T> {
  const token = await ensureDemoToken(role);
  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${token}`,
      ...(init.headers || {}),
    },
  });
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
  getDbSnapshot: (runId: string) =>
    apiFetch<DbSnapshot>(`/simulation/runs/${runId}/db-snapshot`, {}, "judge"),
};
