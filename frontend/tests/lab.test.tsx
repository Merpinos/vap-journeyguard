import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import FailureSimulationLabPage from "@/app/journeyguard/lab/page";
import { setDemoToken } from "@/lib/api";

function renderWithQuery(ui: React.ReactElement) {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>);
}

describe("FE-01 Failure Simulation Lab error handling", () => {
  beforeEach(() => {
    setDemoToken("test-demo-token");
    vi.stubGlobal(
      "WebSocket",
      class {
        onopen: (() => void) | null = null;
        onmessage: (() => void) | null = null;
        onclose: (() => void) | null = null;
        onerror: (() => void) | null = null;
        send() {}
        close() {}
      }
    );
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("shows error alert, recovers controls, and shows no success banner when backend returns 500", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith("/journeys?limit=50")) {
        return new Response(
          JSON.stringify({
            items: [
              {
                journey_id: "11111111-1111-1111-1111-111111111111",
                journey_code: "JRN-1001",
                patient_id: "PAT-1001",
                state: "REGISTERED",
                last_verified_state: "REGISTERED",
                resume_state: null,
                version: 1,
                language: "en",
                is_synthetic: true,
                needs_human: false,
                opened_at: "2026-12-08T10:00:00Z",
                updated_at: "2026-12-08T10:00:00Z",
              },
            ],
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/simulation/scenarios")) {
        return new Response(
          JSON.stringify({
            items: [
              {
                code: "API_FAILURE",
                title: "Scenario 3: Hospital API Failure",
                description: "Test",
                default_slot_id: "SLOT-200-A",
                default_doctor_id: "DOC-200",
                default_report_id: "LAB-3001",
              },
            ],
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/simulation/runs") && init?.method === "POST") {
        return new Response(
          JSON.stringify({
            run_id: "22222222-2222-2222-2222-222222222222",
            scenario_code: "API_FAILURE",
            journey_id: "11111111-1111-1111-1111-111111111111",
            status: "RUNNING",
            faults_active: [],
            assertions: [
              { id: "A1", label: "Check", passed: true, detail: "ok" },
            ],
            outcome: "Passed all checks safely.",
            started_by: "judge",
            started_at: "2026-12-08T10:00:00Z",
            finished_at: null,
            is_synthetic: true,
          }),
          { status: 201 }
        );
      }
      if (url.includes("/faults") && init?.method === "POST") {
        return new Response(
          JSON.stringify({
            error: {
              code: "INTERNAL_SERVER_ERROR",
              message: "Simulated 500 failure",
              details: {},
              correlation_id: "c1",
            },
          }),
          { status: 500 }
        );
      }
      if (url.endsWith("/simulation/runs/22222222-2222-2222-2222-222222222222")) {
        return new Response(
          JSON.stringify({
            run_id: "22222222-2222-2222-2222-222222222222",
            scenario_code: "API_FAILURE",
            journey_id: "11111111-1111-1111-1111-111111111111",
            status: "RUNNING",
            faults_active: [],
            assertions: [{ id: "A1", label: "Check", passed: true, detail: "ok" }],
            outcome: "Passed all checks safely.",
            started_by: "judge",
            started_at: "2026-12-08T10:00:00Z",
            finished_at: null,
            is_synthetic: true,
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/db-snapshot")) {
        return new Response(
          JSON.stringify({
            journey: {
              journey_id: "11111111-1111-1111-1111-111111111111",
              journey_code: "JRN-1001",
              patient_id: "PAT-1001",
              state: "REGISTERED",
              last_verified_state: "REGISTERED",
              resume_state: null,
              needs_human: false,
              version: 1,
              is_synthetic: true,
            },
            requests: [],
            hospital: { appointments: [], request_log: [] },
            tasks: [],
            escalations: [],
            recovery_logs: [],
            events: [],
          }),
          { status: 200 }
        );
      }
      return new Response("{}", { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);

    renderWithQuery(<FailureSimulationLabPage />);

    const startBtn = await screen.findByRole("button", { name: /Start Simulation/i });
    await waitFor(() => expect(startBtn).not.toBeDisabled());
    fireEvent.click(startBtn);

    const faultBtn = await screen.findByRole("button", { name: /Inject API Fault/i });
    await waitFor(() => expect(faultBtn).not.toBeDisabled());
    fireEvent.click(faultBtn);

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(/Simulated 500 failure/i);

    // Controls recover and are not stuck disabled
    await waitFor(() => expect(faultBtn).not.toBeDisabled());
    // No stale success banner shown while error is active
    expect(screen.queryByText(/Passed all checks safely/i)).not.toBeInTheDocument();
  });
});
