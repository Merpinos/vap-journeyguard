/**
 * Reading a call card for the front desk: what the caller wanted, what Vaani did, and what a person should do
 * next. Everything is derived from the call record; nothing here judges the caller's health.
 */
import type { LiveCall } from "./types";
import { LANGUAGE_LABEL } from "./console";

export const TOOL_LABEL: Record<string, string> = {
  verify_caller: "Verified identity",
  register_new_patient: "Registered patient",
  list_available_slots: "Checked open slots",
  book_appointment: "Booked appointment",
  reschedule_appointment: "Rescheduled appointment",
  cancel_appointment: "Cancelled appointment",
  get_appointment_status: "Looked up appointment",
  search_hospital_knowledge: "Checked hospital info",
  transfer_to_staff: "Passed to front desk",
  escalate_to_human_staff: "Alerted clinical staff",
  record_intake: "Saved pre-visit details",
  request_follow_up: "Requested follow-up",
  get_lab_report_status: "Checked lab report",
};

export function toolLabel(name: string): string {
  return TOOL_LABEL[name] ?? name.replace(/_/g, " ");
}

export type CallerKind = "returning" | "new" | "unidentified";

export function callerKind(call: LiveCall): CallerKind {
  const registered = call.turns.some((t) => t.tools.some((x) => x.name === "register_new_patient" && x.outcome === "REGISTERED"));
  if (registered) return "new";
  if (call.identity_verified) return "returning";
  return "unidentified";
}

export const CALLER_KIND_LABEL: Record<CallerKind, string> = {
  returning: "Returning patient",
  new: "New patient",
  unidentified: "Not yet identified",
};

export function channelOf(sessionId: string): string {
  if (sessionId.startsWith("web-")) return "Web call";
  if (sessionId.startsWith("phone-")) return "Phone line";
  if (sessionId.startsWith("eval-")) return "Evaluation run";
  if (sessionId.startsWith("demo-")) return "Demo caller";
  return "Staff console";
}

export function languageOf(call: LiveCall): string {
  return LANGUAGE_LABEL[call.language ?? ""] ?? "English";
}

/** Seconds on the line: to now while live, to the last turn (or hang-up) once ended. */
export function durationSeconds(call: LiveCall, now: number): number {
  const start = new Date(call.started_at).getTime();
  const end = call.status === "ACTIVE" ? now : new Date(call.ended_at ?? call.last_activity_at).getTime();
  return Math.max(0, (end - start) / 1000);
}

/** A two-line summary a receptionist can read at a glance. */
export function summarise(call: LiveCall): string {
  const who = call.caller_name ? call.caller_name : "An unidentified caller";
  const ex = call.extracted ?? {};
  const parts: string[] = [];
  const wanted = call.intent ? call.intent.toLowerCase() : "a general enquiry";
  parts.push(`${who} called about ${wanted}`);
  if (ex.department || ex.doctor) parts.push(`for ${[ex.doctor, ex.department].filter(Boolean).join(", ")}`);
  if (ex.preferred_time) parts.push(`preferring ${ex.preferred_time}`);
  let s = parts.join(" ") + ".";
  if (ex.appointment) s += ` Booked: ${ex.appointment}.`;
  if (call.escalation) s += ` Safety escalation raised (${call.escalation.reason}); a clinician decides next steps.`;
  else if (call.handoff) s += " Asked for a person; the desk should call back.";
  if (!call.identity_verified && !call.escalation) s += " Identity not verified yet.";
  return s;
}

export interface Suggestion {
  text: string;
  tone: "danger" | "care" | "action" | "neutral";
}

export function suggestions(call: LiveCall): Suggestion[] {
  const out: Suggestion[] = [];
  const ex = call.extracted ?? {};
  if (call.escalation) {
    out.push({ text: "Make sure the nurse on duty has picked up the escalation, and log who called back.", tone: "danger" });
  }
  if (call.handoff) out.push({ text: "Call the caller back from Callers waiting and close the handoff.", tone: "care" });
  if (!call.identity_verified && call.status === "ACTIVE" && !call.escalation) {
    out.push({ text: "Caller not verified: Vaani will confirm name and registered mobile before sharing records.", tone: "neutral" });
  }
  if ((ex.department || ex.doctor) && !ex.appointment && !call.escalation) {
    out.push({ text: `Offer the next open ${ex.department ?? "doctor"} slot if the caller hangs up before booking.`, tone: "action" });
  }
  if (ex.appointment) out.push({ text: "Appointment booked and verified with the hospital: an SMS confirmation is on its way.", tone: "neutral" });
  if (ex.intake && Object.keys(ex.intake).length) out.push({ text: "Pre-visit details saved: hand them to the OPD nurse at check-in.", tone: "neutral" });
  if (out.length === 0) out.push({ text: "No action needed: Vaani is handling this call.", tone: "neutral" });
  return out;
}
