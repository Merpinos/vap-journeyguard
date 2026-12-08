import Link from "next/link";
import { Activity, FlaskConical, FileClock, HeartHandshake, ShieldCheck } from "lucide-react";

export default function HomePage() {
  const cards = [
    {
      href: "/journeyguard/lab",
      title: "Failure Simulation Lab",
      desc: "Break the happy path on purpose, inspect real PostgreSQL proof, and verify G1–G4 assertions.",
      icon: FlaskConical,
      badge: "Judge & Staff",
    },
    {
      href: "/journeyguard",
      title: "JourneyGuard Overview",
      desc: "Live health counters, journeys needing attention, and recent audit activity.",
      icon: Activity,
      badge: "Staff & Judge",
    },
    {
      href: "/journey/JRN-1001",
      title: "Patient Journey Passport",
      desc: "Plain-language status tracker for patients — zero jargon or false confirmations.",
      icon: HeartHandshake,
      badge: "Patient View",
    },
    {
      href: "/journeyguard/logs",
      title: "Recovery Logs",
      desc: "Append-only failure detection, reconciliation outcomes, and CSV export.",
      icon: FileClock,
      badge: "Staff & Judge",
    },
    {
      href: "/journeyguard/staff",
      title: "Hospital Staff Dashboard",
      desc: "Emergency alert banner, active journeys queue, pending retry tasks, and human takeover.",
      icon: ShieldCheck,
      badge: "Staff Only",
    },
  ];

  return (
    <main className="mx-auto max-w-5xl px-4 py-10 sm:px-6">
      <div className="mb-8 rounded-2xl border border-[#D0D5DD] bg-gradient-to-r from-[#E3EFFA] to-[#F3F8FD] p-6 sm:p-8">
        <p className="text-sm font-semibold uppercase tracking-wider text-[#123A6B]">
          Team VAP · CODERED&apos;26
        </p>
        <h1 className="mt-2 text-3xl font-bold tracking-tight text-[#0A2540]">
          VAP JourneyGuard Console
        </h1>
        <p className="mt-2 max-w-2xl text-base text-[#475467]">
          Reliability layer for the AI Hospital Receptionist: no false confirmations, no duplicate bookings, no silent loss, and deterministic emergency escalation.
        </p>
      </div>

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {cards.map((c) => {
          const Icon = c.icon;
          return (
            <Link
              key={c.href}
              href={c.href}
              className="group flex flex-col justify-between rounded-xl border border-[#D0D5DD] bg-white p-5 shadow-xs transition hover:border-[#1D6FB8] focus-visible:outline-2 focus-visible:outline-[#1D6FB8]"
            >
              <div>
                <div className="flex items-center justify-between">
                  <span className="inline-flex h-10 w-10 items-center justify-center rounded-lg bg-[#E3EFFA] text-[#123A6B]">
                    <Icon className="h-5 w-5" aria-hidden="true" />
                  </span>
                  <span className="rounded-full bg-[#F3F8FD] px-2.5 py-0.5 text-xs font-semibold text-[#123A6B]">
                    {c.badge}
                  </span>
                </div>
                <h2 className="mt-4 text-lg font-semibold text-[#0A2540] group-hover:text-[#1D6FB8]">
                  {c.title}
                </h2>
                <p className="mt-1.5 text-sm text-[#475467]">{c.desc}</p>
              </div>
              <span className="mt-4 text-sm font-semibold text-[#1D6FB8]">Open screen →</span>
            </Link>
          );
        })}
      </div>
    </main>
  );
}
