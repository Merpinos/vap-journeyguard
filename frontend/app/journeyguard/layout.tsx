"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  Activity,
  ChevronLeft,
  ChevronRight,
  FileClock,
  FlaskConical,
  HeartHandshake,
  Menu,
  Mic,
  ShieldAlert,
  Wifi,
  WifiOff,
  X,
} from "lucide-react";
import { ReactNode, useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { jgApi } from "@/lib/api";

const NAV_ITEMS = [
  { href: "/journeyguard", label: "Overview", description: "System health & urgent attention", icon: Activity },
  { href: "/journeyguard/voice", label: "Voice Receptionist", description: "Call handling & handoffs", icon: Mic },
  { href: "/journeyguard/lab", label: "Simulation Lab", description: "Guided failure & recovery lab", icon: FlaskConical },
  { href: "/journey/JRN-1001", label: "Patient Passport", description: "Plain-language patient view", icon: HeartHandshake },
  { href: "/journeyguard/logs", label: "Recovery Logs", description: "Searchable audit trail", icon: FileClock },
  { href: "/journeyguard/staff", label: "Staff Dashboard", description: "Live queue & escalations", icon: ShieldAlert },
];

export default function JourneyGuardLayout({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const [collapsed, setCollapsed] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);

  const healthQuery = useQuery({
    queryKey: ["layout-health"],
    queryFn: () => jgApi.getOverview(),
    refetchInterval: 15000,
    retry: 1,
  });

  useEffect(() => {
    setMobileOpen(false);
  }, [pathname]);

  useEffect(() => {
    if (!mobileOpen) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") setMobileOpen(false);
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [mobileOpen]);

  const isConnected = Boolean(healthQuery.data) && !healthQuery.isError;
  const isChecking = healthQuery.isLoading;

  const currentNav = NAV_ITEMS.find((item) =>
    item.href === "/journeyguard" ? pathname === "/journeyguard" : pathname?.startsWith(item.href)
  );

  return (
    <div className="min-h-screen bg-canvas text-ink md:flex">
      {/* Desktop Left Sidebar */}
      <aside
        aria-label="Sidebar"
        className={`hidden md:flex md:flex-col md:bg-brand-900 md:text-white transition-all duration-200 ${
          collapsed ? "md:w-[76px]" : "md:w-64"
        }`}
      >
        <div className="flex h-16 items-center justify-between border-b border-white/10 px-4">
          <Link href="/journeyguard" className="flex items-center gap-3 min-w-0">
            <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-vermilion text-white">
              <ShieldAlert className="h-4 w-4" aria-hidden="true" />
            </span>
            {!collapsed && (
              <div className="min-w-0">
                <p className="truncate text-sm font-bold leading-tight">VAP JourneyGuard</p>
                <p className="truncate text-[11px] text-brand-300">Reliability Console</p>
              </div>
            )}
          </Link>
          <button
            type="button"
            onClick={() => setCollapsed((prev) => !prev)}
            aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
            title={collapsed ? "Expand sidebar" : "Collapse sidebar"}
            className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg text-brand-200 hover:bg-white/10 hover:text-white focus-visible:outline-2 focus-visible:outline-white"
          >
            {collapsed ? <ChevronRight className="h-4 w-4" /> : <ChevronLeft className="h-4 w-4" />}
          </button>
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
                title={collapsed ? `${item.label} — ${item.description}` : item.description}
                className={`relative flex min-h-[44px] items-center gap-3 rounded-lg px-3 py-2 text-sm font-semibold transition focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-white ${
                  active ? "bg-white/15 text-white" : "text-brand-200 hover:bg-white/5 hover:text-white"
                } ${collapsed ? "justify-center px-2" : ""}`}
              >
                {active && (
                  <span aria-hidden="true" className="absolute inset-y-2 left-0 w-1 rounded-r-full bg-vermilion" />
                )}
                <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
                {!collapsed && <span className="truncate">{item.label}</span>}
              </Link>
            );
          })}
        </nav>

        {!collapsed && (
          <div className="border-t border-white/10 p-4 text-xs text-brand-300">
            <p className="font-semibold text-white">Synthetic Demo Mode</p>
            <p className="mt-0.5">No real PHI. Faults target mock_hospital.* only.</p>
          </div>
        )}
      </aside>

      {/* Mobile Drawer */}
      {mobileOpen && (
        <div className="fixed inset-0 z-50 flex md:hidden" role="dialog" aria-modal="true" aria-label="Mobile navigation">
          <div
            className="fixed inset-0 bg-black/50"
            aria-hidden="true"
            onClick={() => setMobileOpen(false)}
          />
          <div className="relative flex w-72 max-w-[85vw] flex-col bg-brand-900 text-white shadow-xl">
            <div className="flex h-14 items-center justify-between border-b border-white/10 px-4">
              <div className="flex items-center gap-2.5">
                <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-vermilion text-white">
                  <ShieldAlert className="h-4 w-4" aria-hidden="true" />
                </span>
                <span className="text-sm font-bold">VAP JourneyGuard</span>
              </div>
              <button
                type="button"
                onClick={() => setMobileOpen(false)}
                aria-label="Close navigation menu"
                className="flex h-10 w-10 items-center justify-center rounded-lg text-brand-200 hover:bg-white/10 hover:text-white"
              >
                <X className="h-5 w-5" />
              </button>
            </div>
            <nav aria-label="Mobile drawer navigation" className="flex-1 space-y-1 p-3">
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
                    className={`flex min-h-[44px] items-center gap-3 rounded-lg px-3 py-2 text-sm font-semibold ${
                      active ? "bg-white/15 text-white" : "text-brand-200 hover:bg-white/5 hover:text-white"
                    }`}
                  >
                    <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
                    <div>
                      <p>{item.label}</p>
                      <p className="text-[11px] font-normal text-brand-300">{item.description}</p>
                    </div>
                  </Link>
                );
              })}
            </nav>
          </div>
        </div>
      )}

      {/* Main Content */}
      <div className="flex-1 pb-8">
        <header className="sticky top-0 z-20 flex h-14 items-center justify-between border-b border-line bg-card/95 px-4 backdrop-blur-md md:h-16 md:px-6">
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={() => setMobileOpen(true)}
              aria-label="Open navigation menu"
              className="flex h-10 w-10 items-center justify-center rounded-lg border border-line bg-surface-3 text-ink hover:bg-surface-2 md:hidden"
            >
              <Menu className="h-5 w-5" />
            </button>
            <div className="flex items-center gap-2.5">
              <span className="font-semibold text-brand-900">
                {currentNav ? currentNav.label : "JourneyGuard"}
              </span>
              <span
                className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-semibold ${
                  isChecking
                    ? "border-line bg-surface-2 text-muted"
                    : isConnected
                    ? "border-success-border bg-success-surface text-success-strong"
                    : "border-danger-border bg-danger-surface text-danger-strong"
                }`}
                title={isConnected ? "Backend API connected" : "Backend connection issue"}
              >
                {isConnected ? (
                  <Wifi className="h-3 w-3" aria-hidden="true" />
                ) : (
                  <WifiOff className="h-3 w-3" aria-hidden="true" />
                )}
                <span>{isChecking ? "Checking..." : isConnected ? "System Connected" : "Offline"}</span>
              </span>
            </div>
          </div>

          <Link
            href="/journeyguard"
            className="inline-flex min-h-[40px] items-center rounded-lg px-3 text-sm font-semibold text-cobalt hover:bg-brand-100 focus-visible:outline-2 focus-visible:outline-cobalt"
          >
            Console Home
          </Link>
        </header>
        <main className="mx-auto max-w-7xl p-4 sm:p-6">{children}</main>
      </div>
    </div>
  );
}
