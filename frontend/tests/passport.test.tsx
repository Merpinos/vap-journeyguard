import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import axe from "axe-core";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import PatientPassportPage from "@/app/journey/[code]/page";
import { StatusChip } from "@/components/ui/StatusChip";
import { clearDemoTokens, setDemoToken } from "@/lib/api";
import type { PassportData } from "@/lib/types";

vi.mock("next/navigation", () => ({
  useParams: () => ({ code: "JRN-1001" }),
}));

const PATIENT_PASSPORT: PassportData = {
  journey_id: "11111111-1111-1111-1111-111111111111",
  journey_code: "JRN-1001",
  language: "en",
  patient_first_name: "Aarav",
  status_label: "Appointment confirmed",
  status_tone: "success",
  truth_level: "VERIFIED",
  what_happens_next:
    "Your visit with Dr. A. Patel (Cardiology) is confirmed. Please arrive 15 minutes before your appointment time.",
  steps: [
    { id: "registered", label: "Registered", status: "done" },
    { id: "appointment", label: "Appointment", status: "done" },
    { id: "visit", label: "Visit", status: "active" },
    { id: "report", label: "Report", status: "waiting" },
    { id: "followup", label: "Follow-up", status: "waiting" },
  ],
  completed: ["Registered", "Appointment confirmed (APT-555)"],
  pending: [],
  appointment: {
    doctor: "Dr. A. Patel",
    department: "Cardiology",
    when: "2026-12-09T10:00:00Z",
    reference: "APT-555",
  },
  report: {
    test: "CBC Blood Count",
    status: "Not ready yet",
  },
  next_followup: null,
  recovery_notes: ["Your call was cut off. We checked with the hospital and your progress is safe."],
};

describe("FE-04 Patient Journey Passport & FE-02 Accessibility", () => {
  beforeEach(() => {
    clearDemoTokens();
    setDemoToken("patient-token", "patient");
    setDemoToken("staff-token", "staff");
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

  it("FE-04: shows plain-language status without raw enum names, internal UUIDs, or word engine in patient view", async () => {
    const fetchMock = vi.fn(async (_input: RequestInfo | URL, init?: RequestInit) => {
      const headers = (init?.headers || {}) as Record<string, string>;
      const auth = headers.Authorization || "";
      if (auth.includes("staff-token")) {
        return new Response(
          JSON.stringify({
            ...PATIENT_PASSPORT,
            technical_details: {
              state: "APPOINTMENT_CONFIRMED",
              last_verified_state: "APPOINTMENT_CONFIRMED",
              needs_human: false,
              events: [
                {
                  seq: 1,
                  event_type: "BOOKING_CONFIRMED",
                  from: "APPOINTMENT_PROCESSING",
                  to: "APPOINTMENT_CONFIRMED",
                  ts: "2026-12-08T10:01:00Z",
                },
              ],
            },
          }),
          { status: 200 }
        );
      }
      return new Response(JSON.stringify(PATIENT_PASSPORT), { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);

    const { container } = render(<PatientPassportPage />);

    await waitFor(() => {
      expect(screen.getByText("Hello, Aarav")).toBeInTheDocument();
    });

    expect(screen.getByText("Appointment confirmed")).toBeInTheDocument();
    expect(screen.getByText(/What happens next:/)).toBeInTheDocument();
    expect(screen.getByText(/Dr\. A\. Patel · Cardiology/)).toBeInTheDocument();
    expect(screen.getByText("Ref APT-555")).toBeInTheDocument();

    const bodyText = container.textContent || "";
    expect(bodyText).not.toMatch(/APPOINTMENT_CONFIRMED|UNKNOWN_OUTCOME|PENDING_VERIFICATION|SERVICE_UNAVAILABLE|HUMAN_REVIEW_REQUIRED/);
    expect(bodyText).not.toContain("11111111-1111-1111-1111-111111111111");
    expect(bodyText.toLowerCase()).not.toContain("engine");

    // Language switcher translates patient status to Hindi cleanly
    fireEvent.click(screen.getByRole("button", { name: "हिन्दी" }));
    expect(screen.getByText("नमस्ते, Aarav")).toBeInTheDocument();
    expect(screen.getByText("अपॉइंटमेंट पक्का हो गया है")).toBeInTheDocument();

    // Staff toggle reveals technical audit details when switched ON
    fireEvent.click(screen.getByRole("button", { name: /EN/ }));
    fireEvent.click(screen.getByRole("switch", { name: /Staff technical details/i }));
    await waitFor(() => {
      expect(screen.getByText("Technical Audit Details")).toBeInTheDocument();
    });
    expect(screen.getByText("BOOKING_CONFIRMED")).toBeInTheDocument();
  });

  it("FE-02: Passport and StatusChip pass WCAG axe-core audit with zero critical/serious issues and non-color indicators", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response(JSON.stringify(PATIENT_PASSPORT), { status: 200 }))
    );

    const { container } = render(
      <div>
        <StatusChip state="APPOINTMENT_CONFIRMED" />
        <StatusChip state="ESCALATED" />
        <PatientPassportPage />
      </div>
    );

    await waitFor(() => {
      expect(screen.getByText("Hello, Aarav")).toBeInTheDocument();
    });

    // StatusChip uses both SVG icon and readable text
    const chips = container.querySelectorAll("svg");
    expect(chips.length).toBeGreaterThan(2);

    const results = await axe.run(container);
    const severe = results.violations.filter(
      (v) => v.impact === "critical" || v.impact === "serious"
    );
    expect(severe).toEqual([]);
  });
});
