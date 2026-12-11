"use client";

import { useCallback, useEffect, useState } from "react";
import { useParams } from "next/navigation";
import { PassportView } from "../../../components/passport/PassportView";
import { ErrorState } from "../../../components/ui/ErrorState";
import { CardSkeleton } from "../../../components/ui/Skeleton";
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
      <main className="mx-auto max-w-4xl p-6 space-y-4">
        <CardSkeleton lines={2} />
        <CardSkeleton lines={4} />
      </main>
    );
  }

  if (error && !passport) {
    return (
      <main className="mx-auto max-w-4xl p-6">
        <ErrorState
          title="Unable to connect to JourneyGuard"
          message="We're having trouble loading your care passport. Your appointment information has not been changed."
          technicalDetails={error}
          onRetry={() => void loadPassport(staffMode ? "staff" : "patient")}
        />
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
