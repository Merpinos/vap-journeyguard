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

    fireEvent.click(screen.getByText(/Demo Shortcuts & Keyboard Fallback/i));
    fireEvent.click(screen.getByRole("button", { name: /2\. Hinglish Prep/i }));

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
