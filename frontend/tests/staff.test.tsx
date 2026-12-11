import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import axe from "axe-core";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import JourneyGuardOverviewPage from "@/app/journeyguard/reliability/page";
import FailureSimulationLabPage from "@/app/journeyguard/lab/page";
import RecoveryLogsPage from "@/app/journeyguard/logs/page";
import HospitalStaffDashboardPage from "@/app/journeyguard/staff/page";
import { clearDemoTokens, setDemoToken } from "@/lib/api";

class MockWebSocket {
  static instances: MockWebSocket[] = [];
  onopen: (() => void) | null = null;
  onmessage: ((ev: { data: string }) => void) | null = null;
  onclose: (() => void) | null = null;
  onerror: (() => void) | null = null;
  url: string;

  constructor(url: string) {
    this.url = url;
    MockWebSocket.instances.push(this);
  }

  send() {}
  close() {}

  emitMessage(data: unknown) {
    this.onmessage?.({ data: JSON.stringify(data) });
  }
}

function renderWithQuery(ui: React.ReactElement) {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>);
}

function installDefaultFetchMock(getEscalations: () => unknown[] = () => []) {
  return vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    if (url.endsWith("/voice/calls")) {
      return new Response(JSON.stringify({ items: [] }), { status: 200 });
    }
    if (url.endsWith("/escalations")) {
      return new Response(JSON.stringify({ items: getEscalations() }), { status: 200 });
    }
    if (url.includes("/journeys?limit=50")) {
      return new Response(
        JSON.stringify({
          items: [
            {
              journey_id: "11111111-1111-1111-1111-111111111111",
              journey_code: "JRN-1001",
              patient_id: "PAT-1001",
              state: "APPOINTMENT_PROCESSING",
              last_verified_state: "REGISTERED",
              resume_state: null,
              version: 2,
              language: "en",
              is_synthetic: true,
              needs_human: false,
              opened_at: "2026-12-08T10:00:00Z",
              updated_at: "2026-12-08T10:01:00Z",
            },
          ],
        }),
        { status: 200 }
      );
    }
    if (url.includes("/tasks") && (!init?.method || init.method === "GET")) {
      return new Response(
        JSON.stringify({
          items: [
            {
              task_id: "22222222-2222-2222-2222-222222222222",
              journey_id: "11111111-1111-1111-1111-111111111111",
              task_type: "RETRY_BOOKING",
              status: "RETRY_SCHEDULED",
              depends_on_type: "HOSPITAL_API",
              depends_on_ref: "SLOT-200-A",
              attempts: 1,
              last_error: "NO_RESPONSE",
            },
          ],
        }),
        { status: 200 }
      );
    }
    if (url.includes("/events")) {
      return new Response(
        JSON.stringify({
          items: [
            {
              event_id: 1,
              seq: 1,
              event_type: "BOOKING_INTENT_SAVED",
              from_state: "REGISTERED",
              to_state: "APPOINTMENT_PROCESSING",
              actor_type: "VOICE_AGENT",
              source: "VOICE_AGENT",
              payload: {},
              created_at: "2026-12-08T10:01:00Z",
            },
          ],
        }),
        { status: 200 }
      );
    }
    if (url.endsWith("/takeover")) {
      return new Response(
        JSON.stringify({
          journey_id: "11111111-1111-1111-1111-111111111111",
          needs_human: true,
          state: "APPOINTMENT_PROCESSING",
        }),
        { status: 200 }
      );
    }
    if (url.endsWith("/dashboard/overview")) {
      return new Response(
        JSON.stringify({
          kpis: {
            active_journeys: 1,
            recovered_today: 2,
            pending_actions: 1,
            failed_operations_open: 0,
            escalation_alerts_open: 0,
          },
          needs_attention: [
            {
              journey_id: "11111111-1111-1111-1111-111111111111",
              journey_code: "JRN-1001",
              patient_id: "PAT-1001",
              state: "SERVICE_UNAVAILABLE",
              needs_human: false,
              updated_at: "2026-12-08T10:01:00Z",
            },
          ],
          recent_activity: [
            {
              event_id: 1,
              journey_id: "11111111-1111-1111-1111-111111111111",
              seq: 1,
              event_type: "BOOKING_RETRY_SCHEDULED",
              from_state: "APPOINTMENT_PROCESSING",
              to_state: "SERVICE_UNAVAILABLE",
              actor_type: "SYSTEM",
              created_at: "2026-12-08T10:01:00Z",
            },
          ],
        }),
        { status: 200 }
      );
    }
    if (url.includes("/recovery-logs")) {
      return new Response(
        JSON.stringify({
          items: [
            {
              recovery_id: "33333333-3333-3333-3333-333333333333",
              journey_id: "11111111-1111-1111-1111-111111111111",
              failure_type: "CALL_DROP",
              detected_at: "2026-12-08T10:01:00Z",
              detected_by: "VOICE_GATEWAY",
              recovery_action: "Reconciled hospital slot",
              outcome: "RECOVERED",
              resolved_at: "2026-12-08T10:02:00Z",
              staff_intervention: false,
              staff_user_id: null,
              details: {},
              simulation_run_id: null,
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
              code: "CALL_DROP",
              title: "Call Drop Mid-Booking",
              description: "Drops call after submit.",
              default_slot_id: "SLOT-200-A",
              default_doctor_id: "DOC-200",
              default_report_id: "LAB-3001",
            },
          ],
        }),
        { status: 200 }
      );
    }
    return new Response(JSON.stringify({}), { status: 200 });
  });
}

describe("FE-03 Staff Dashboard Escalations & FE-02 Multi-Screen Accessibility", () => {
  beforeEach(() => {
    MockWebSocket.instances = [];
    clearDemoTokens();
    setDemoToken("staff-token", "staff");
    setDemoToken("judge-token", "judge");
    vi.stubGlobal("WebSocket", MockWebSocket);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("FE-03: renders UrgentAlertBanner with role=alert and focuses it on WebSocket escalation", async () => {
    let activeEscalations: unknown[] = [];
    const fetchMock = installDefaultFetchMock(() => activeEscalations);
    vi.stubGlobal("fetch", fetchMock);

    render(<HospitalStaffDashboardPage />);

    await waitFor(() => {
      expect(screen.getByText("JRN-1001")).toBeInTheDocument();
    });
    expect(MockWebSocket.instances.length).toBeGreaterThanOrEqual(1);

    const staffWs = MockWebSocket.instances.find((w) => w.url.endsWith("/ws/staff"));
    expect(staffWs).toBeDefined();

    await act(async () => {
      activeEscalations = [
        {
          escalation_id: "99999999-9999-9999-9999-999999999999",
          journey_id: "11111111-1111-1111-1111-111111111111",
          risk_source: "KEYWORD_FALLBACK",
          urgency: "IMMEDIATE",
          status: "OPEN",
          concern_summary: "Severe chest tightness reported",
          unfinished_request: "Cardiology booking",
          triggered_at: "2026-12-08T10:02:00Z",
          ack_deadline_at: new Date(Date.now() + 120_000).toISOString(),
          acknowledged_by: null,
        },
      ];
      staffWs?.onopen?.();
      staffWs?.emitMessage({
        type: "escalation.created",
        escalation_id: "99999999-9999-9999-9999-999999999999",
        journey_id: "11111111-1111-1111-1111-111111111111",
        risk_source: "KEYWORD_FALLBACK",
        urgency: "IMMEDIATE",
        concern_summary: "Severe chest tightness reported",
      });
    });

    const alertBanner = await screen.findByRole("alert", {
      name: "Urgent patient escalation",
    });
    expect(alertBanner).toBeInTheDocument();
    expect(document.activeElement).toBe(alertBanner);
    expect(screen.getByText(/Severe chest tightness reported/)).toBeInTheDocument();

    // Staff Take over triggers POST /takeover
    fireEvent.click(screen.getByRole("button", { name: "Take over" }));
    await waitFor(() => {
      expect(
        fetchMock.mock.calls.some(([u, req]) => String(u).endsWith("/takeover") && req?.method === "POST")
      ).toBe(true);
    });
  });

  it("Live Calls: a voice.call stream event shows the call, its escalation reason and mock notifications", async () => {
    vi.stubGlobal("fetch", installDefaultFetchMock());
    render(<HospitalStaffDashboardPage />);
    await screen.findByText(/No calls yet/);

    const staffWs = MockWebSocket.instances.find((w) => w.url.endsWith("/ws/staff"));
    await act(async () => {
      staffWs?.onopen?.();
      staffWs?.emitMessage({
        v: 1,
        type: "voice.call",
        call: {
          session_id: "sess-1",
          status: "ACTIVE",
          started_at: "2026-12-09T10:00:00Z",
          last_activity_at: new Date().toISOString(),
          caller_name: null,
          identity_verified: false,
          language: "hinglish",
          intent: "Emergency / handoff",
          journey_id: "11111111-1111-1111-1111-111111111111",
          journey_code: "JRN-1001",
          journey_state: "ESCALATED",
          extracted: {},
          escalation: { reason: "Chest pain / cardiac symptoms", at: "2026-12-09T10:00:05Z", source: "safety_rule" },
          turn_count: 1,
          turns: [
            {
              at: "2026-12-09T10:00:05Z",
              caller: "seene mein dard ho raha hai",
              reply: "I am connecting you with our medical staff now.",
              tools: [{ name: "escalate_to_human_staff", outcome: "done" }],
              sources: [],
              safety: "EMERGENCY",
              latency_ms: 90,
            },
          ],
          notifications: [
            { channel: "Pager", to: "On-call front desk", text: "URGENT voice call", at: "2026-12-09T10:00:05Z", status: "QUEUED (mock)" },
          ],
        },
      });
    });

    expect(await screen.findByText(/Escalated: Chest pain \/ cardiac symptoms/)).toBeInTheDocument();
    expect(screen.getByText("Unidentified caller")).toBeInTheDocument();
    expect(screen.getByText(/seene mein dard/)).toBeInTheDocument();
    expect(screen.getByText(/Pager → On-call front desk/)).toBeInTheDocument();
  });

  it("Handoffs: a caller waiting for a person is listed with the summary and can be closed with a note", async () => {
    let open = true;
    const base = installDefaultFetchMock();
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith("/handoffs")) {
        const items = open
          ? [
              {
                handoff_id: "task-1",
                journey_id: "11111111-1111-1111-1111-111111111111",
                journey_code: "JRN-2001",
                caller_name: "Kabir Mehta",
                reason: "CALLER_REQUEST",
                summary: "Caller asked to speak to a person. | Caller said: question about my bill",
                unfinished_request: { intent: "booking", department: "Cardiology" },
                status: "PENDING",
                requested_at: "2026-12-09T10:00:00Z",
                waiting_s: 95,
              },
            ]
          : [];
        return new Response(JSON.stringify({ items }), { status: 200 });
      }
      if (url.endsWith("/tasks/task-1") && init?.method === "PATCH") {
        open = false;
        return new Response(JSON.stringify({ task_id: "task-1", status: "DONE" }), { status: 200 });
      }
      return base(input, init);
    });
    vi.stubGlobal("fetch", fetchMock);
    render(<HospitalStaffDashboardPage />);

    expect(await screen.findByText("Kabir Mehta")).toBeInTheDocument();
    expect(screen.getByText("Asked for a person")).toBeInTheDocument();
    expect(screen.getByText(/question about my bill/)).toBeInTheDocument();
    expect(screen.getByText(/booking · Cardiology/)).toBeInTheDocument();

    const done = screen.getByRole("button", { name: /Spoke to caller/ });
    expect(done).toBeDisabled(); // a note is required
    fireEvent.change(screen.getByLabelText(/Note for Kabir Mehta/), { target: { value: "Explained the bill" } });
    fireEvent.click(done);

    await waitFor(() =>
      expect(
        fetchMock.mock.calls.some(
          ([u, req]) =>
            String(u).endsWith("/tasks/task-1") &&
            req?.method === "PATCH" &&
            String(req.body).includes('"action":"RESOLVE"')
        )
      ).toBe(true)
    );
    expect(await screen.findByText(/No one is waiting/)).toBeInTheDocument();
  });

  it("Call back: a caller handed to the front desk can be called back from their call card and the waiting list", async () => {
    const base = installDefaultFetchMock();
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        if (String(input).endsWith("/handoffs")) {
          return new Response(
            JSON.stringify({
              items: [
                {
                  handoff_id: "task-7",
                  journey_id: "11111111-1111-1111-1111-111111111111",
                  journey_code: "JRN-2002",
                  caller_name: "Asha Rao",
                  reason: "CALLER_REQUEST",
                  summary: "Caller asked to speak to a person.",
                  unfinished_request: null,
                  callback_phone: "+919812345678",
                  desk_alert: { status: "SENT", at: "2026-12-09T10:00:02Z" },
                  status: "PENDING",
                  requested_at: "2026-12-09T10:00:00Z",
                  waiting_s: 30,
                },
              ],
            }),
            { status: 200 }
          );
        }
        return base(input, init);
      })
    );
    render(<HospitalStaffDashboardPage />);
    await screen.findByText("Asha Rao");

    const staffWs = MockWebSocket.instances.find((w) => w.url.endsWith("/ws/staff"));
    await act(async () => {
      staffWs?.onopen?.();
      staffWs?.emitMessage({
        v: 1,
        type: "voice.call",
        call: {
          session_id: "web-7",
          status: "ENDED",
          started_at: "2026-12-09T09:59:00Z",
          last_activity_at: "2026-12-09T10:00:00Z",
          ended_at: "2026-12-09T10:00:10Z",
          caller_name: "Asha Rao",
          identity_verified: true,
          language: "en",
          intent: "Staff handoff",
          journey_id: "11111111-1111-1111-1111-111111111111",
          journey_code: "JRN-2002",
          journey_state: "REGISTERED",
          extracted: {},
          escalation: null,
          handoff: { reason: "Caller asked for a person", summary: "", at: "2026-12-09T10:00:00Z", handoff_id: "task-7" },
          turn_count: 1,
          turns: [],
          notifications: [],
        },
      });
    });

    const links = await screen.findAllByRole("link", { name: "Call back +91 98123 45678" });
    expect(links).toHaveLength(2); // the waiting list and the call's own card
    links.forEach((link) => expect(link).toHaveAttribute("href", "tel:+919812345678"));
    expect(screen.getByText("Ended")).toBeInTheDocument();
    expect(screen.getByText(/Waiting 30s for the front desk/)).toBeInTheDocument();

    const waitingList = screen.getByRole("heading", { name: /Callers waiting for a person/ });
    const liveCalls = screen.getByRole("heading", { name: /Live Calls/ });
    expect(waitingList.compareDocumentPosition(liveCalls) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("FE-02: Overview, Recovery Logs, Staff Dashboard, and Simulation Lab pass WCAG axe-core audit", async () => {
    vi.stubGlobal("fetch", installDefaultFetchMock());

    const views = [
      <JourneyGuardOverviewPage key="overview" />,
      <RecoveryLogsPage key="logs" />,
      <HospitalStaffDashboardPage key="staff" />,
      renderWithQuery(<FailureSimulationLabPage key="lab" />).container,
    ];

    // Check Overview, Logs, Staff rendered separately
    for (let i = 0; i < 3; i++) {
      const { container, unmount } = render(views[i] as React.ReactElement);
      await waitFor(() => {
        expect(container.textContent?.length).toBeGreaterThan(20);
      });
      const results = await axe.run(container);
      const severe = results.violations.filter(
        (v) => v.impact === "critical" || v.impact === "serious"
      );
      expect(severe).toEqual([]);
      unmount();
    }

    // Check Lab container
    const labContainer = views[3] as HTMLElement;
    await waitFor(() => {
      expect(labContainer.textContent).toContain("Failure Simulation Lab");
    });
    const labResults = await axe.run(labContainer);
    const labSevere = labResults.violations.filter(
      (v) => v.impact === "critical" || v.impact === "serious"
    );
    expect(labSevere).toEqual([]);
  });

  it("safely renders JSONB object unfinished_request and NOTIFIED escalation controls", async () => {
    const fetchMock = installDefaultFetchMock(() => [
      {
        escalation_id: "88888888-8888-8888-8888-888888888888",
        journey_id: "11111111-1111-1111-1111-111111111111",
        risk_source: "CIRCUIT_BREAKER",
        urgency: "EMERGENT",
        status: "NOTIFIED",
        concern_summary: "Severe chest pain during call",
        unfinished_request: { slot_id: "SLOT-200-A" },
        triggered_at: "2026-12-08T10:02:00Z",
        ack_deadline_at: null,
        acknowledged_by: null,
      },
    ]);
    vi.stubGlobal("fetch", fetchMock);

    render(<HospitalStaffDashboardPage />);

    expect(
      await screen.findByRole("alert", { name: "Urgent patient escalation" })
    ).toBeInTheDocument();
    expect(screen.getByText(/Slot SLOT-200-A/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Acknowledge" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Handoff complete" })).toBeInTheDocument();
  });
});
