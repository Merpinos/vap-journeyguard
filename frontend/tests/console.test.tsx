import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import axe from "axe-core";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import LiveCallsPage from "@/app/journeyguard/calls/page";
import EscalationsPage from "@/app/journeyguard/escalations/page";
import OverviewPage from "@/app/journeyguard/page";
import PatientsPage from "@/app/journeyguard/patients/page";
import { ToastProvider } from "@/components/console/ui";
import { clearDemoTokens, setDemoToken } from "@/lib/api";

vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(""),
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
  usePathname: () => "/journeyguard",
}));

const NOW = new Date().toISOString();
const LIVE_CALL = {
  session_id: "web-abc123",
  status: "ACTIVE",
  started_at: new Date(Date.now() - 65_000).toISOString(),
  last_activity_at: NOW,
  caller_name: "Kavya Menon",
  identity_verified: false,
  language: "en",
  intent: "Booking",
  journey_id: null,
  journey_code: null,
  journey_state: null,
  patient_id: null,
  extracted: { department: "Cardiology" },
  escalation: null,
  handoff: null,
  turn_count: 2,
  turns: [
    { at: NOW, caller: "Hello, I want to book an appointment with a cardiologist.", reply: "Certainly. Have you visited our hospital before?", tools: [], sources: [], safety: null, latency_ms: 900 },
    { at: NOW, caller: "No, this is my first visit.", reply: "I can help you register. May I have your name?", tools: [{ name: "list_available_slots", outcome: "done" }], sources: [], safety: null, latency_ms: 1200 },
  ],
  notifications: [],
};

const ANALYTICS = {
  range: "today",
  total_calls: 12,
  outcomes: { AI_RESOLVED: 9, HANDOFF: 2, EMERGENCY: 1 },
  ai_resolution_rate: 0.75,
  human_rate: 0.25,
  verified_rate: 0.5,
  booking: { attempted: 5, booked: 4, conversion: 0.8 },
  response_ms: { median: 1800, p90: 3200 },
  avg_duration_s: 95,
  avg_turns: 4.2,
  series: Array.from({ length: 24 }, (_, h) => ({ label: `${String(h).padStart(2, "0")}:00`, calls: h === 10 ? 12 : 0, ai: h === 10 ? 9 : 0, person: h === 10 ? 3 : 0 })),
  hourly: Array.from({ length: 24 }, (_, h) => ({ hour: h, calls: h === 10 ? 12 : 0 })),
  peak_hour: 10,
  intents: [{ name: "Booking", calls: 5 }],
  languages: [{ name: "English", calls: 12 }],
  channels: [{ name: "Web call page", calls: 12 }],
};

const ESCALATION = {
  escalation_id: "e-1",
  journey_id: "j-1",
  journey_code: "JRN-1009",
  session_id: null,
  patient_id: "PAT-1004",
  patient_name: "Sneha Verma",
  phone_masked: "+91 98••• ••204",
  risk_source: "CIRCUIT_BREAKER",
  urgency: "EMERGENT",
  status: "NOTIFIED",
  concern_summary: "Caller mentioned chest pain",
  triggered_at: NOW,
  ack_deadline_at: null,
  acknowledged_at: null,
  acknowledged_by: null,
  handoff_completed_at: null,
  resolution_note: null,
};

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });

function fetchMock() {
  return vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    if (url.includes("/control")) return json({ action: JSON.parse(String(init?.body)).action, caller_told: true, message: "Front desk will call you back." });
    if (url.endsWith("/voice/calls")) return json({ items: [LIVE_CALL] });
    if (url.includes("/console/analytics")) return json(ANALYTICS);
    if (url.includes("/console/escalations")) return json({ counts: { NOTIFIED: 1 }, items: [ESCALATION] });
    if (url.includes("/console/appointments")) return json({ start: "2026-12-11", days: 7, doctors: [], slots: [], appointments: [], hospital_reachable: true });
    if (url.includes("/console/patients")) {
      return json({
        total: 1,
        items: [
          {
            patient_id: "PAT-1003", full_name: "Rohan Kulkarni", phone_masked: "+91 98••• ••122", language: "en", journey_id: "j-3",
            journey_code: "JRN-1003", state: "APPOINTMENT_CONFIRMED", needs_human: false, is_synthetic: false, registered_at: NOW,
            last_activity_at: NOW, next_appointment: null, calls: 1,
          },
        ],
      });
    }
    if (url.endsWith("/handoffs")) return json({ items: [] });
    if (url.endsWith("/voice/status")) return json({ llm_configured: true, speech_configured: true });
    return json({});
  });
}

function renderPage(ui: React.ReactElement) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <ToastProvider>{ui}</ToastProvider>
    </QueryClientProvider>
  );
}

async function expectNoAxeViolations(container: HTMLElement) {
  const results = await axe.run(container, { rules: { "color-contrast": { enabled: false } } });
  expect(results.violations.map((v) => `${v.id}: ${v.help}`)).toEqual([]);
}

describe("Front-desk console", () => {
  let fetchSpy: ReturnType<typeof fetchMock>;

  beforeEach(() => {
    clearDemoTokens();
    setDemoToken("staff-token", "staff");
    fetchSpy = fetchMock();
    vi.stubGlobal("fetch", fetchSpy);
    vi.stubGlobal(
      "ResizeObserver",
      class {
        observe() {}
        unobserve() {}
        disconnect() {}
      }
    );
  });
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("Live Calls shows the transcript, Vaani's summary and suggested actions", async () => {
    renderPage(<LiveCallsPage />);
    expect(await screen.findByText("Hello, I want to book an appointment with a cardiologist.")).toBeInTheDocument();
    expect(screen.getByText("I can help you register. May I have your name?")).toBeInTheDocument();
    expect(screen.getAllByText("Kavya Menon").length).toBeGreaterThan(0);
    expect(screen.getByText(/called about booking for Cardiology/)).toBeInTheDocument();
    expect(screen.getByText(/Offer the next open Cardiology slot/)).toBeInTheDocument();
    expect(screen.getByText("Checked open slots")).toBeInTheDocument();
  });

  it("Transfer goes straight through; End Call asks first, then tells the caller", async () => {
    renderPage(<LiveCallsPage />);
    fireEvent.click(await screen.findByRole("button", { name: /Transfer to Receptionist/ }));
    await waitFor(() =>
      expect(fetchSpy).toHaveBeenCalledWith(expect.stringContaining("/voice/calls/web-abc123/control"), expect.objectContaining({ body: JSON.stringify({ action: "transfer" }) }))
    );
    expect(await screen.findByText(/Transferred: the caller is in Callers waiting/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /^End Call$/ }));
    const dialog = await screen.findByRole("dialog", { name: "End Call?" });
    expect(fetchSpy).not.toHaveBeenCalledWith(expect.anything(), expect.objectContaining({ body: JSON.stringify({ action: "end" }) }));
    fireEvent.click(within(dialog).getByRole("button", { name: "End Call" }));
    await waitFor(() =>
      expect(fetchSpy).toHaveBeenCalledWith(expect.stringContaining("/control"), expect.objectContaining({ body: JSON.stringify({ action: "end" }) }))
    );
  });

  it("Overview shows the day's numbers and the live call, and passes an axe audit", async () => {
    const { container } = renderPage(<OverviewPage />);
    expect((await screen.findAllByText("Handled by AI")).length).toBeGreaterThan(0);
    expect(await screen.findByText("75% resolved without a person")).toBeInTheDocument();
    expect(await screen.findByRole("link", { name: /Human takeover/ })).toHaveAttribute("href", "/journeyguard/calls?call=web-abc123");
    await expectNoAxeViolations(container);
  });

  it("Escalation Centre says Vaani never diagnoses and lists escalations by priority", async () => {
    const { container } = renderPage(<EscalationsPage />);
    expect(await screen.findByText("Sneha Verma")).toBeInTheDocument();
    expect(screen.getByText("P1 · Emergency")).toBeInTheDocument();
    expect(screen.getByText("Vaani never diagnoses.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Take it/ })).toBeInTheDocument();
    await expectNoAxeViolations(container);
  });

  it("Patients lists records with masked mobile numbers", async () => {
    const { container } = renderPage(<PatientsPage />);
    expect(await screen.findByText("Rohan Kulkarni")).toBeInTheDocument();
    expect(screen.getByText("+91 98••• ••122")).toBeInTheDocument();
    expect(screen.getByText("Appointment confirmed")).toBeInTheDocument();
    await expectNoAxeViolations(container);
  });
});
