import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import axe from "axe-core";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import VoiceReceptionistPage from "@/app/journeyguard/voice/page";
import { clearDemoTokens, setDemoToken } from "@/lib/api";

describe("PS 01 Voice Receptionist Console & Accessibility", () => {
  beforeEach(() => {
    clearDemoTokens();
    setDemoToken("staff-token", "staff");
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("executes preset voice turn, renders grounded knowledge/safety alerts, and passes axe-core WCAG check", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/voice/status")) {
        return new Response(
          JSON.stringify({
            speech_configured: true,
            llm_configured: true,
            stt_provider: "smallest-pulse",
            tts_provider: "smallest-lightning-v3.1",
            voice_id: "chinmayi",
            stt_language: "hi",
            llm_model: "gpt-5-nano",
            embedding_model: "text-embedding-3-small",
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/patients")) {
        return new Response(
          JSON.stringify({
            items: [
              {
                patient_id: "PAT-1001",
                full_name: "Aarav Sharma",
                phone: "0000000001",
                language: "en",
                journey_id: "11111111-1111-1111-1111-111111111111",
                journey_code: "JRN-1001",
                state: "REGISTERED",
                needs_human: false,
                is_synthetic: true,
              },
            ],
          }),
          { status: 200 }
        );
      }
      if (url.includes("/patients/PAT-1001/record")) {
        return new Response(
          JSON.stringify({
            patient: {
              patient_id: "PAT-1001",
              full_name: "Aarav Sharma",
              phone: "0000000001",
              language: "en",
            },
            journey: {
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
            all_journeys: [],
            appointment_requests: [],
            checkpoints: [],
            lab_reports: [{ report_id: "LAB-3001", test_name: "CBC", status: "PENDING", ready_at: null }],
            hospital_appointments: [],
            storage_tables: {
              patient: "public.patients",
              journey: "journeyguard.patient_journeys",
            },
          }),
          { status: 200 }
        );
      }
      if (url.includes("/slots")) {
        return new Response(
          JSON.stringify({
            slots: [
              {
                slot_id: "SLOT-201-B",
                doctor_id: "DOC-201",
                doctor_name: "Dr. Priya Sharma",
                department: "General Medicine",
                starts_at: "2026-12-09T05:30:00Z",
                display_time_ist: "09 Dec 2026, 11:00 AM IST",
                time_12h: "11:00 AM",
                status: "OPEN",
              },
            ],
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/voice/turn")) {
        return new Response(
          JSON.stringify({
            session_id: "voice-demo-session",
            transcript: "Do I need fasting for lipid profile?",
            reply_text: "For Lipid Profile tests, please fast 10 to 12 hours overnight.",
            audio_wav_b64: null,
            language_detected: "en",
            journey_id: "11111111-1111-1111-1111-111111111111",
            journey_code: "JRN-1001",
            patient_id: "PAT-1001",
            journey_state: "REGISTERED",
            tool_calls: [{ name: "search_hospital_knowledge", result: {} }],
            grounded_sources: [
              { doc_id: "KB-PREP-FASTING-BLOOD", title: "Fasting Blood Panel Prep", score: 0.89 },
            ],
            safety_trigger: null,
            ai_boundary: { ai_components: [], deterministic_components: [] },
            latencies_ms: { total_ms: 420.5 },
          }),
          { status: 200 }
        );
      }
      return new Response(JSON.stringify({}), { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);

    const { container } = render(<VoiceReceptionistPage />);

    await waitFor(() => {
      expect(screen.getByText(/Speech Live \(Smallest AI\)/)).toBeInTheDocument();
    });

    expect(screen.getByRole("button", { name: /Start Live Call/i })).toBeInTheDocument();
    expect(screen.getByText(/Hands-Free Continuous Voice Mode/i)).toBeInTheDocument();
    expect(screen.getByTestId("waveform-bar-0")).toBeInTheDocument();
    expect(screen.getByTestId("waveform-bar-4")).toBeInTheDocument();
    expect(await screen.findByText(/Dr\. Priya Sharma/)).toBeInTheDocument();
    // A call starts from an unidentified caller: nothing is pre-loaded or pre-verified.
    expect(screen.getByLabelText(/Caller \(staff may pre-select/)).toHaveValue("__NEW__");
    expect(fetchMock.mock.calls.some(([u]) => String(u).includes("/record"))).toBe(false);

    fireEvent.click(screen.getByText(/Demo Shortcuts & Keyboard Fallback/i));
    fireEvent.click(screen.getByRole("button", { name: /3\. Pre-visit preparation/i }));

    await waitFor(() => {
      expect(screen.getByText(/fast 10 to 12 hours overnight/i)).toBeInTheDocument();
    });
    expect(screen.getByText("KB-PREP-FASTING-BLOOD")).toBeInTheDocument();

    const results = await axe.run(container);
    const severe = results.violations.filter(
      (v) => v.impact === "critical" || v.impact === "serious"
    );
    expect(severe).toEqual([]);
  });
});
