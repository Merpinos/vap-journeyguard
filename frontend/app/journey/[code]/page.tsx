"use client";

import { useCallback, useEffect, useState } from "react";
import { useParams } from "next/navigation";
import { PassportView } from "../../../components/passport/PassportView";
import { useJourneyStream } from "../../../hooks/useJourneyStream";
import { jgApi } from "../../../lib/api";
import type { SupportedLang } from "../../../lib/i18n";
import type { PassportData } from "../../../lib/types";

export default function PatientPassportPage() {
  const params = useParams<{ code: string }>();
  const journeyCode = params?.code || "JRN-1001";

  const [passport, setPassport] = useState<PassportData | null>(null);
  const [lang, setLang] = useState<SupportedLang>("en");
  const [staffMode, setStaffMode] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadPassport = useCallback(
    async (role: "patient" | "staff") => {
      try {
        setError(null);
        const data = await jgApi.getPassportByCode(journeyCode, role);
        setPassport(data);
        if (data.language === "hi" && !passport) {
          setLang("hi");
        }
      } catch (err) {
        setError(err instanceof Error ? err.message : "Unable to load your care passport.");
      } finally {
        setLoading(false);
      }
    },
    [journeyCode, passport]
  );

  useEffect(() => {
    void loadPassport(staffMode ? "staff" : "patient");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [journeyCode, staffMode]);

  const { connected } = useJourneyStream(
    passport?.journey_id || null,
    () => {
      void loadPassport(staffMode ? "staff" : "patient");
    },
    staffMode ? "staff" : "patient"
  );

  if (loading && !passport) {
    return (
      <main className="mx-auto max-w-4xl p-6">
        <div className="rounded-xl border border-[#D0D5DD] bg-white p-8 text-center text-[#475467]">
          Loading your care passport...
        </div>
      </main>
    );
  }

  if (error && !passport) {
    return (
      <main className="mx-auto max-w-4xl p-6">
        <div role="alert" className="rounded-xl border border-[#B42318]/30 bg-[#FEF2F2] p-6 text-[#B42318]">
          <h1 className="text-lg font-bold">Passport unavailable</h1>
          <p className="mt-1 text-sm">{error}</p>
        </div>
      </main>
    );
  }

  if (!passport) return null;

  return (
    <PassportView
      passport={passport}
      lang={lang}
      onChangeLang={setLang}
      staffMode={staffMode}
      onToggleStaffMode={() => setStaffMode((prev) => !prev)}
      liveConnected={connected}
    />
  );
}
