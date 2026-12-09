"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Activity, FileClock, FlaskConical, HeartHandshake, Mic, ShieldAlert } from "lucide-react";
import { ReactNode } from "react";

const NAV_ITEMS = [
  { href: "/journeyguard", label: "Overview", icon: Activity },
  { href: "/journeyguard/voice", label: "Voice Receptionist", icon: Mic },
  { href: "/journeyguard/lab", label: "Simulation Lab", icon: FlaskConical },
  { href: "/journey/JRN-1001", label: "Passport", icon: HeartHandshake },
  { href: "/journeyguard/logs", label: "Recovery Logs", icon: FileClock },
  { href: "/journeyguard/staff", label: "Staff Dashboard", icon: ShieldAlert },
];

export default function JourneyGuardLayout({ children }: { children: ReactNode }) {
  const pathname = usePathname();

  return (
    <div className="min-h-screen bg-canvas text-ink md:flex">
      {/* Desktop Left Sidebar */}
      <aside className="hidden md:flex md:w-64 md:flex-col md:bg-brand-900 md:text-white">
        <div className="flex h-16 items-center gap-3 border-b border-white/10 px-5">
          <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-vermilion text-white">
            <ShieldAlert className="h-4 w-4" aria-hidden="true" />
          </span>
          <div>
            <p className="text-sm font-bold leading-tight">VAP JourneyGuard</p>
            <p className="text-[11px] text-brand-300">Reliability Console</p>
          </div>
        </div>
        <nav aria-label="Primary navigation" className="flex-1 space-y-1 p-3">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const active =
              item.href === "/journeyguard"
                ? pathname === "/journeyguard"
                : pathname?.startsWith(item.href);
            return (
              <Link
                key={item.href}
                href={item.href}
                aria-current={active ? "page" : undefined}
                className={`relative flex min-h-[44px] items-center gap-3 rounded-lg px-3 py-2 text-sm font-semibold transition focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-white ${
                  active ? "bg-white/10 text-white" : "text-brand-200 hover:bg-white/5 hover:text-white"
                }`}
              >
                {active && (
                  <span aria-hidden="true" className="absolute inset-y-2 left-0 w-1 rounded-r-full bg-vermilion" />
                )}
                <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
                <span>{item.label}</span>
              </Link>
            );
          })}
        </nav>
        <div className="border-t border-white/10 p-4 text-xs text-brand-300">
          <p className="font-semibold text-white">Synthetic Demo Mode</p>
          <p className="mt-0.5">No real PHI. Faults target mock_hospital.* only.</p>
        </div>
      </aside>

      {/* Main Content */}
      <div className="flex-1 pb-20 md:pb-6">
        <header className="sticky top-0 z-20 flex h-14 items-center justify-between border-b border-line bg-card/90 px-4 backdrop-blur-md md:h-16 md:px-6">
          <div className="flex items-center gap-2">
            <span className="font-semibold text-brand-900">JourneyGuard</span>
            <span className="rounded-full bg-brand-100 px-2.5 py-0.5 text-xs font-semibold text-brand-800">
              Truth Ladder Active
            </span>
          </div>
          <Link
            href="/"
            className="inline-flex min-h-[44px] items-center rounded-lg px-3 text-sm font-semibold text-cobalt hover:bg-brand-100 focus-visible:outline-2 focus-visible:outline-cobalt"
          >
            Console Home
          </Link>
        </header>
        <main className="mx-auto max-w-7xl p-4 sm:p-6">{children}</main>
      </div>

      {/* Mobile Bottom Tab Bar */}
      <nav
        aria-label="Mobile navigation"
        className="fixed inset-x-0 bottom-0 z-30 flex h-16 items-center justify-around border-t border-line bg-card px-1 md:hidden"
      >
        {NAV_ITEMS.map((item) => {
          const Icon = item.icon;
          const active =
            item.href === "/journeyguard"
              ? pathname === "/journeyguard"
              : pathname?.startsWith(item.href);
          return (
            <Link
              key={item.href}
              href={item.href}
              className={`flex min-h-[44px] min-w-[44px] flex-col items-center justify-center rounded-lg px-2 text-[11px] font-semibold ${
                active ? "text-brand-800" : "text-muted"
              }`}
            >
              <Icon className="h-4 w-4" aria-hidden="true" />
              <span className="mt-0.5 truncate max-w-[64px]">{item.label.split(" ")[0]}</span>
            </Link>
          );
        })}
      </nav>
    </div>
  );
}
