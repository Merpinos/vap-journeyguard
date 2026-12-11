"use client";

import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { BadgeCheck, CalendarPlus, DoorOpen, Languages } from "lucide-react";

import { BookingModal } from "@/components/console/BookingModal";
import { Badge, buttonClass, ErrorNote, Monogram, PageHeader, Segmented, Skeleton } from "@/components/console/ui";
import { consoleApi, DOCTOR_PROFILES, FALLBACK_DOCTORS, istDate, istDay, istTime } from "@/lib/console";

export default function DoctorsPage() {
  const today = istDay();
  const [dept, setDept] = useState("all");
  const [booking, setBooking] = useState<string | null>(null);
  const week = useQuery({ queryKey: ["console", "appointments", today, 7, ""], queryFn: () => consoleApi.appointments({ start: today, days: 7 }) });
  const doctors = week.data?.doctors.length ? week.data.doctors : FALLBACK_DOCTORS;
  const departments = useMemo(() => Array.from(new Set(doctors.map((d) => d.department))), [doctors]);
  const now = Date.now();

  return (
    <div>
      <PageHeader
        eyebrow="OPD roster"
        title="Doctor Schedule"
        description="Who is consulting, where, and when the next open slot is. Slots come live from the hospital's scheduling system."
        actions={
          <Segmented
            label="Department"
            value={departments.includes(dept) ? dept : "all"}
            onChange={setDept}
            options={[{ value: "all", label: "All" }, ...departments.slice(0, 5).map((d) => ({ value: d, label: d }))]}
          />
        }
      />
      <ErrorNote error={week.error} />
      <div className="grid gap-5 sm:grid-cols-2 xl:grid-cols-3">
        {week.isLoading
          ? Array.from({ length: 6 }, (_, i) => <Skeleton key={i} className="h-[380px] rounded-2xl" />)
          : doctors
              .filter((d) => dept === "all" || d.department === dept)
              .map((d) => {
                const p = DOCTOR_PROFILES[d.doctor_id];
                const mine = (week.data?.slots ?? []).filter((s) => s.doctor_id === d.doctor_id);
                const todays = mine.filter((s) => istDay(new Date(s.starts_at)) === today);
                const next = mine.find((s) => s.status === "OPEN" && new Date(s.starts_at).getTime() > now);
                const openToday = todays.filter((s) => s.status === "OPEN" && new Date(s.starts_at).getTime() > now).length;
                const booked = todays.filter((s) => s.status !== "OPEN").length;
                return (
                  <article key={d.doctor_id} className="group overflow-hidden rounded-2xl border border-line bg-card shadow-[0_1px_2px_rgba(27,36,32,0.05)]">
                    <div className="relative h-56 bg-brand-100">
                      {p?.photo ? (
                        // eslint-disable-next-line @next/next/no-img-element
                        <img
                          src={p.photo.replace("w=480&h=480", "w=640&h=560")}
                          alt={`Portrait of ${d.name}`}
                          loading="lazy"
                          className="h-full w-full object-cover transition duration-500 group-hover:scale-[1.02]"
                        />
                      ) : (
                        <div className="flex h-full items-center justify-center bg-brand-900">
                          <Monogram name={d.name} size={96} tone="bone" />
                        </div>
                      )}
                      <span className="absolute left-3 top-3">
                        <Badge tone={openToday ? "success" : "neutral"} dot>
                          {openToday ? `${openToday} open today` : todays.some((t) => new Date(t.starts_at).getTime() > now) ? "Full today" : todays.length ? "OPD over for today" : "Not in OPD today"}
                        </Badge>
                      </span>
                      {p?.credit && <span className="absolute bottom-1.5 right-2 text-[10px] text-white/80 [text-shadow:0_1px_2px_rgba(0,0,0,0.6)]">Photo: {p.credit}</span>}
                    </div>
                    <div className="p-5">
                      <div className="flex items-start justify-between gap-2">
                        <div>
                          <h2 className="text-base font-semibold text-ink">{d.name}</h2>
                          <p className="text-sm font-medium text-action-ink">{d.department}</p>
                        </div>
                        <BadgeCheck className="h-5 w-5 shrink-0 text-cobalt" aria-label="Registered with the hospital" />
                      </div>
                      <p className="mt-1 text-xs text-muted">
                        {p?.qualification} · {p?.experience} years
                      </p>
                      <dl className="mt-4 space-y-1.5 text-xs text-ink-2">
                        <div className="flex items-center gap-2">
                          <DoorOpen className="h-3.5 w-3.5 text-subtle" aria-hidden="true" />
                          <dt className="sr-only">Room</dt>
                          <dd>
                            {p?.room} · {p?.days}
                          </dd>
                        </div>
                        <div className="flex items-center gap-2">
                          <Languages className="h-3.5 w-3.5 text-subtle" aria-hidden="true" />
                          <dt className="sr-only">Languages</dt>
                          <dd>{p?.languages.join(", ")}</dd>
                        </div>
                      </dl>
                      <div className="mt-4 rounded-xl bg-surface-3 px-3 py-2.5 text-xs">
                        <p className="text-subtle">Next open slot</p>
                        <p className="mt-0.5 font-semibold text-ink">
                          {next ? `${istDate(next.starts_at, { weekday: "short", day: "numeric", month: "short" })}, ${istTime(next.starts_at)}` : "None this week"}
                        </p>
                        <p className="mt-1 text-subtle">
                          Today: {booked} booked · {openToday} open
                        </p>
                      </div>
                      <button type="button" className={`${buttonClass.secondary} mt-4 w-full`} onClick={() => setBooking(d.doctor_id)} disabled={!next}>
                        <CalendarPlus className="h-4 w-4" aria-hidden="true" /> Book with {d.name.replace(/^Dr\.\s*/, "Dr. ").split(" ").slice(0, 2).join(" ")}
                      </button>
                    </div>
                  </article>
                );
              })}
      </div>
      <p className="mt-6 text-xs text-subtle">
        Doctors are fictional. Portraits are stock photographs from Unsplash, credited on each card, standing in for the hospital&apos;s staff.
      </p>
      <BookingModal open={!!booking} onClose={() => setBooking(null)} doctorId={booking} />
    </div>
  );
}
