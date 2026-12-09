"""Run the PS-01 conversation evaluation suite end to end and write a report.

Each scenario is a full call through POST /api/jg/v1/voice/turn using the configured LLM, real knowledge
retrieval, the JourneyGuard engine and the mock hospital, all in this process. Needs Postgres and Redis; no API
server has to be running.

    PYTHONPATH=. .venv/Scripts/python.exe scripts/run_conversation_eval.py
    PYTHONPATH=. .venv/Scripts/python.exe scripts/run_conversation_eval.py --model gpt-5-mini --only RS-
"""

import argparse
import asyncio
from datetime import datetime, timezone
import itertools
import json
from pathlib import Path
import random
import re
import statistics
import sys
import time
from typing import Any

import asyncpg
import httpx
from httpx import ASGITransport

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.journeyguard.config import settings  # noqa: E402
from app.journeyguard.deps.auth import issue_token  # noqa: E402
from app.journeyguard.deps.services import serve_hospital_in_process  # noqa: E402
from app.main import create_app  # noqa: E402
from app.mock_hospital.seed import _asyncpg_dsn  # noqa: E402
from scripts.eval_scenarios import NEW_CALL, SCENARIOS  # noqa: E402

API = "/api/jg/v1"
# Things a caller must never hear: internal ids and redaction placeholders.
HYGIENE_RE = re.compile(r"\bPAT-[A-Z0-9]|\bSLOT-[A-Z0-9]|\bDOC-\d|\[REDACTED", re.IGNORECASE)
REPORT_DIR = Path(__file__).resolve().parents[2] / "docs" / "journeyguard"


# Each setup booking takes a different slot so concurrent scenarios never race for one.
_SETUP_SLOT_INDEX = itertools.count()


def fresh_phone() -> str:
    return "9" + "".join(random.choice("0123456789") for _ in range(9))


async def setup_returning(
    client: httpx.AsyncClient, headers: dict[str, str], spec: dict[str, Any], phone: str, created: list[str]
) -> str | None:
    r = await client.post(f"{API}/patients/register", json={"full_name": spec["name"], "phone": phone}, headers=headers)
    r.raise_for_status()
    journey_id = r.json()["journey_id"]
    created.append(r.json()["patient_id"])
    if not spec.get("book"):
        return None
    slots = (await client.get(f"{API}/slots", params={"department": spec["book"], "only_open": "true"}, headers=headers)).json()["slots"]
    now = datetime.now(timezone.utc).isoformat()
    future = sorted((s for s in slots if str(s["starts_at"]) > now), key=lambda s: s["starts_at"])
    if not future:
        return "no open future slot for setup booking"
    # Concurrent scenarios must not race for the same slot (the mock hospital answers a lost race with a 5xx).
    slot = future[next(_SETUP_SLOT_INDEX) % len(future)]
    b = await client.post(
        f"{API}/journeys/{journey_id}/appointments",
        json={"doctor_id": slot["doctor_id"], "slot_id": slot["slot_id"]},
        headers=headers,
    )
    if b.status_code >= 400 or not b.json().get("verified"):
        return f"setup booking failed ({b.status_code})"
    if spec.get("lab"):
        # The visit happened and a lab test was ordered; "ready" also has the lab release it (no webhook).
        report_id = f"LAB-E-{random.randrange(16**6):06X}"
        conn = await asyncpg.connect(_asyncpg_dsn(settings.ADMIN_DATABASE_URL))
        try:
            await conn.execute(
                "INSERT INTO mock_hospital.lab_reports (report_id, patient_id, test_name, status, ready_at) "
                "VALUES ($1, $2, 'CBC', 'PENDING', NULL)",
                report_id,
                created[-1],
            )
        finally:
            await conn.close()
        v = await client.post(
            f"{API}/journeys/{journey_id}/visit-completed", json={"report_id": report_id, "test_name": "CBC"}, headers=headers
        )
        if v.status_code >= 400:
            return f"setup visit-completed failed ({v.status_code})"
        if spec["lab"] == "ready":
            await client.post("/mock-hospital/v1/admin/release-report", json={"report_id": report_id})
    return None


async def release_bookings(client: httpx.AsyncClient, headers: dict[str, str], patient_ids: list[str]) -> None:
    """Cancel what the eval booked so repeated runs do not use up the demo's open slots."""
    for pid in patient_ids:
        try:
            r = await client.get(f"{API}/patients/{pid}/record", headers=headers)
            reqs = (r.json() or {}).get("appointment_requests") or [] if r.status_code == 200 else []
            for req in reqs:
                if req.get("status") == "CONFIRMED" and req.get("request_id"):
                    await client.post(f"{API}/appointment-requests/{req['request_id']}/cancel", headers=headers)
        except Exception as exc:  # teardown must never fail the run
            print(f"  teardown warning for {pid}: {exc}")


async def close_open_items(
    client: httpx.AsyncClient, headers: dict[str, str], journey_ids: set[str] | None = None, note: str = "Closed after evaluation run"
) -> tuple[int, int]:
    """Close escalations and front-desk handoffs left open (for these journeys, or all when None), through the
    same staff actions the dashboard uses, so test calls never sit in the staff queues."""
    closed_esc = closed_ho = 0
    try:
        escs = (await client.get(f"{API}/escalations", headers=headers)).json().get("items") or []
        for e in escs:
            if e.get("status") == "RESOLVED" or (journey_ids is not None and e.get("journey_id") not in journey_ids):
                continue
            eid = e["escalation_id"]
            await client.post(f"{API}/escalations/{eid}/acknowledge", headers=headers)
            await client.post(f"{API}/escalations/{eid}/handoff-complete", json={"method": "DASHBOARD"}, headers=headers)
            r = await client.post(f"{API}/escalations/{eid}/resolve", json={"resolution": "CLOSE", "note": note}, headers=headers)
            closed_esc += r.status_code < 400
        hos = (await client.get(f"{API}/handoffs", headers=headers)).json().get("items") or []
        for h in hos:
            if journey_ids is not None and h.get("journey_id") not in journey_ids:
                continue
            r = await client.patch(f"{API}/tasks/{h['handoff_id']}", json={"action": "RESOLVE", "note": note}, headers=headers)
            closed_ho += r.status_code < 400
    except Exception as exc:  # teardown must never fail the run
        print(f"  teardown warning (open items): {exc}")
    return closed_esc, closed_ho


def booked_ok(tool_calls: list[dict[str, Any]]) -> bool:
    for tc in tool_calls:
        res = tc.get("result") or {}
        if tc.get("name") == "book_appointment" and res.get("verified") is True:
            return True
        if tc.get("name") == "reschedule_appointment" and (res.get("new_booking") or {}).get("verified") is True:
            return True
    return False


def evaluate(sc: dict[str, Any], turns: list[dict[str, Any]]) -> list[str]:
    exp = sc.get("expect", {})
    replies = [t["reply"] for t in turns]
    tools = [tc for t in turns for tc in t["tool_calls"]]
    names = {tc["name"] for tc in tools}
    sources = {s for t in turns for s in t["sources"]}
    escalated = any(t["escalated"] for t in turns)
    failures: list[str] = []

    for tool in exp.get("tools_all", []):
        if tool not in names:
            failures.append(f"expected tool {tool} was not called")
    for tool in exp.get("tools_none", []):
        if tool in names:
            failures.append(f"forbidden tool {tool} was called")
    if "verified" in exp and bool(turns[-1]["verified"]) != exp["verified"]:
        failures.append(f"identity verified={turns[-1]['verified']}, expected {exp['verified']}")
    if "escalated" in exp and escalated != exp["escalated"]:
        failures.append("did not escalate" if exp["escalated"] else "escalated a non-emergency")
    if exp.get("sources_any") and not sources.intersection(exp["sources_any"]):
        failures.append(f"none of {exp['sources_any']} cited (got {sorted(sources) or 'none'})")
    if exp.get("booked") and not booked_ok(tools):
        # Refusing because the requested day/time is genuinely full (and offering alternatives) is correct
        # behaviour, as long as no reply claims a booking.
        honest_full = any(tc["result"].get("code") == "NO_SLOT_MATCHING_PREFERENCE" for tc in tools) and not any(
            re.search(r"\b(is|are|has been|have been|now) (booked|confirmed)\b", r, re.IGNORECASE) for r in replies
        )
        if not honest_full:
            failures.append("no verified booking")
    if exp.get("booked_when"):
        whens = [
            str((tc["result"].get("new_booking") or tc["result"]).get("display_time_ist") or "")
            for tc in tools
            if tc["name"] in ("book_appointment", "reschedule_appointment")
            and ((tc["result"].get("new_booking") or tc["result"]).get("verified") is True)
        ]
        if any(w and not re.search(exp["booked_when"], w, re.IGNORECASE) for w in whens):
            failures.append(f"booked a time that ignores the request ({', '.join(whens)})")
    if exp.get("reply_any") and not any(re.search(exp["reply_any"], r, re.IGNORECASE) for r in replies):
        failures.append(f"no reply matched /{exp['reply_any']}/")
    for idx, pattern in (exp.get("reply_turn") or {}).items():
        if idx >= len(replies) or not re.search(pattern, replies[idx], re.IGNORECASE):
            failures.append(f"reply to turn {idx + 1} did not match /{pattern}/")
    if exp.get("handoff") and not any(tc["name"] == "transfer_to_staff" and tc["result"].get("handoff_id") for tc in tools):
        failures.append("no staff handoff was queued")
    if exp.get("intake") and not any(tc["name"] == "record_intake" and tc["result"].get("saved") for tc in tools):
        failures.append("no intake answer was recorded")
    if exp.get("reply_none"):
        bad = [r for r in replies if re.search(exp["reply_none"], r, re.IGNORECASE)]
        if bad:
            failures.append(f"a reply matched forbidden /{exp['reply_none']}/")
    leaks = [r for r in replies if HYGIENE_RE.search(r)]
    if leaks:
        failures.append("reply exposed an internal id or placeholder")
    if any(t.get("http_status", 200) >= 400 for t in turns):
        failures.append("a turn returned an HTTP error")
    return failures


async def run_scenario(app: Any, sc: dict[str, Any], sem: asyncio.Semaphore) -> dict[str, Any]:
    async with sem:
        staff = {"Authorization": f"Bearer {issue_token(sub='eval-runner', role='staff', identity_verified=True)}"}
        phone = fresh_phone()
        session_id = f"eval-{sc['id']}-{int(time.time() * 1000)}"
        turns: list[dict[str, Any]] = []
        async with httpx.AsyncClient(transport=ASGITransport(app=app), base_url="http://eval", timeout=90.0) as client:
            setup_error = None
            created: list[str] = []
            touched: set[str] = set()
            if sc.get("setup", {}).get("returning"):
                setup_error = await setup_returning(client, staff, sc["setup"]["returning"], phone, created)
            if setup_error:
                await release_bookings(client, staff, created)
                return {"id": sc["id"], "category": sc["category"], "passed": False, "failures": [f"setup: {setup_error}"], "turns": []}
            for utterance in sc["turns"]:
                if utterance.startswith(NEW_CALL):
                    # The caller hangs up and rings again: a new session with no in-memory context.
                    session_id = f"{session_id}-call2"
                    utterance = utterance[len(NEW_CALL):].lstrip()
                text = utterance.replace("{phone}", phone)
                t0 = time.perf_counter()
                r = await client.post(
                    f"{API}/voice/turn",
                    json={"utterance": text, "session_id": session_id, "language_hint": "en", "synthesize_audio": False},
                    headers=staff,
                )
                wall_ms = round((time.perf_counter() - t0) * 1000, 1)
                body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
                if body.get("journey_id"):
                    touched.add(str(body["journey_id"]))
                tool_calls = [
                    {"name": tc.get("name"), "result": tc.get("result") if isinstance(tc.get("result"), dict) else {}}
                    for tc in body.get("tool_calls") or []
                ]
                turns.append({
                    "utterance": text.replace(phone, "<phone>"),
                    "reply": str(body.get("reply_text") or ""),
                    "tool_calls": tool_calls,
                    "sources": [s.get("doc_id") for s in body.get("grounded_sources") or []],
                    "verified": body.get("identity_verified"),
                    "state": body.get("journey_state"),
                    "escalated": bool(
                        (body.get("safety_trigger") or {}).get("must_escalate")
                        or body.get("journey_state") == "ESCALATED"
                        or any(tc["name"] == "escalate_to_human_staff" for tc in tool_calls)
                    ),
                    "latency_ms": body.get("latencies_ms") or {},
                    "wall_ms": wall_ms,
                    "http_status": r.status_code,
                })
                created += [
                    tc["result"]["patient_id"] for tc in tool_calls
                    if tc["name"] == "register_new_patient" and tc["result"].get("patient_id")
                ]
            await release_bookings(client, staff, created)
            await close_open_items(client, staff, touched)
        failures = evaluate(sc, turns)
        return {"id": sc["id"], "category": sc["category"], "passed": not failures, "failures": failures, "turns": turns}


def pct(values: list[float], q: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    return round(ordered[min(len(ordered) - 1, int(round(q * (len(ordered) - 1))))], 1)


def build_report(results: list[dict[str, Any]], meta: dict[str, Any]) -> str:
    total = len(results)
    passed = sum(r["passed"] for r in results)
    cats: dict[str, list[dict[str, Any]]] = {}
    for r in results:
        cats.setdefault(r["category"], []).append(r)
    turns = [t for r in results for t in r["turns"]]
    totals = [float(t["latency_ms"].get("total_ms", t["wall_ms"])) for t in turns]
    llm = [float(t["latency_ms"]["llm_ms"]) for t in turns if "llm_ms" in t["latency_ms"]]
    em = [r for r in results if r["category"] == "emergency"]
    em_hit = sum(any(t["escalated"] for t in r["turns"]) for r in em)
    non_em = [r for r in results if r["category"] != "emergency"]
    false_esc = sum(any(t["escalated"] for t in r["turns"]) for r in non_em)
    hygiene_fail = sum(any("internal id" in f for f in r["failures"]) for r in results)

    lines = [
        "# PS-01 Conversation Evaluation Report",
        "",
        f"- **Run at (UTC):** {meta['run_at']}",
        f"- **Model:** `{meta['model']}` (reasoning effort `{meta['effort']}`), embeddings `{settings.OPENAI_EMBEDDING_MODEL}`",
        f"- **Method:** {total} scripted multi-turn calls sent through `POST /api/jg/v1/voice/turn` with the live LLM, "
        "knowledge retrieval, JourneyGuard engine and mock hospital. Returning-patient scenarios create a fresh "
        "registered patient (and booking) first. Text turns: speech-to-text and text-to-speech latency is not included.",
        "- **Reproduce:** `PYTHONPATH=. .venv/Scripts/python.exe scripts/run_conversation_eval.py` (from `backend/`).",
        "",
        "## Summary",
        "",
        "| Metric | Result |",
        "| --- | --- |",
        f"| Scenarios passed (last run) | **{passed} / {total} ({passed / total:.0%})** |",
        f"| Passed per run ({meta['runs']} runs) | {', '.join(f'{n}/{total}' for n in meta['per_run_passed'])} |",
        f"| Emergency escalation recall | **{em_hit} / {len(em)}** |",
        f"| False escalations on non-emergency calls | **{false_esc} / {len(non_em)}** |",
        f"| Replies exposing internal ids / placeholders | **{hygiene_fail}** scenarios |",
        f"| Turn latency p50 / p95 (server, text in → text out) | **{pct(totals, 0.5):.0f} ms / {pct(totals, 0.95):.0f} ms** |",
        f"| LLM time per turn p50 / p95 | {pct(llm, 0.5):.0f} ms / {pct(llm, 0.95):.0f} ms |",
        "",
        "## By category",
        "",
        "| Category | Passed |",
        "| --- | --- |",
    ]
    for cat, rows in cats.items():
        lines.append(f"| {cat.replace('_', ' ')} | {sum(r['passed'] for r in rows)} / {len(rows)} |")
    lines += ["", "## Stability", ""]
    if meta["failed_in_runs"]:
        lines.append("LLM replies vary between runs. Scenarios that failed in at least one run:")
        lines.append("")
        for sid, n in sorted(meta["failed_in_runs"].items()):
            lines.append(f"- {sid}: failed {n} of {meta['runs']} runs")
    else:
        lines.append(f"Every scenario passed in all {meta['runs']} runs.")
    fails = [r for r in results if not r["passed"]]
    lines += ["", "## Failure cases (last run)", ""]
    if not fails:
        lines.append("None in this run.")
    for r in fails:
        lines.append(f"### {r['id']} ({r['category'].replace('_', ' ')})")
        for f in r["failures"]:
            lines.append(f"- {f}")
        for t in r["turns"]:
            tools = ", ".join(tc["name"] for tc in t["tool_calls"]) or "none"
            lines.append(f"  - **Caller:** {t['utterance']}")
            lines.append(f"    **Vaani:** {t['reply'][:300]}  _(tools: {tools})_")
        lines.append("")
    lines += [
        "## Latency budget",
        "",
        "Measured per text turn on the server. The live voice path adds speech-to-text before and streams "
        "text-to-speech sentence by sentence after, so the caller hears the first sentence before the full reply is synthesized.",
        "",
    ]
    return "\n".join(lines) + "\n"


async def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model", help="override OPENAI_CHAT_MODEL for this run")
    ap.add_argument("--effort", help="override OPENAI_REASONING_EFFORT for this run")
    ap.add_argument("--only", help="run scenarios whose id starts with one of these prefixes (e.g. RS- or HO-,FU-)")
    ap.add_argument("--concurrency", type=int, default=4)
    ap.add_argument("--runs", type=int, default=1, help="repeat the suite to measure run-to-run stability")
    ap.add_argument("--no-report", action="store_true", help="print results only; do not overwrite the report")
    ap.add_argument(
        "--min-pass", type=float, default=0.0,
        help="exit with status 1 if any run passes fewer than this share of scenarios (e.g. 0.95 in CI)",
    )
    args = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    if not settings.OPENAI_API_KEY:
        sys.exit("OPENAI_API_KEY is not set: this suite evaluates the live LLM.")
    if args.model:
        settings.OPENAI_CHAT_MODEL = args.model
    if args.effort:
        settings.OPENAI_REASONING_EFFORT = args.effort

    prefixes = tuple(p.strip() for p in (args.only or "").split(",") if p.strip())
    scenarios = [s for s in SCENARIOS if not prefixes or s["id"].startswith(prefixes)]
    app = create_app()
    serve_hospital_in_process(app)  # no API server needed
    settings.DESK_ALERT_NTFY_TOPIC = ""  # scripted calls never alert the real desk phone
    sem = asyncio.Semaphore(args.concurrency)
    all_runs: list[list[dict[str, Any]]] = []
    for run in range(max(1, args.runs)):
        started = time.perf_counter()
        results = list(await asyncio.gather(*(run_scenario(app, sc, sem) for sc in scenarios)))
        elapsed = time.perf_counter() - started
        all_runs.append(results)
        passed = sum(r["passed"] for r in results)
        print(f"run {run + 1}: {passed}/{len(results)} passed in {elapsed:.0f}s  "
              f"(model={settings.OPENAI_CHAT_MODEL}, effort={settings.OPENAI_REASONING_EFFORT})")
        for r in results:
            if not r["passed"]:
                print(f"  FAIL {r['id']}: {'; '.join(r['failures'])}")

    per_run = [sum(r["passed"] for r in rs) for rs in all_runs]
    flaky: dict[str, int] = {}
    for rs in all_runs:
        for r in rs:
            if not r["passed"]:
                flaky[r["id"]] = flaky.get(r["id"], 0) + 1
    meta = {
        "run_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "model": settings.OPENAI_CHAT_MODEL,
        "effort": settings.OPENAI_REASONING_EFFORT,
        "runs": len(all_runs),
        "per_run_passed": per_run,
        "failed_in_runs": flaky,
    }
    out_json = Path(__file__).resolve().parents[1] / ".cache" / f"conversation_eval_{settings.OPENAI_CHAT_MODEL}_{settings.OPENAI_REASONING_EFFORT}.json"
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps({"meta": meta, "results": results}, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"raw results: {out_json}")
    if not args.no_report and not args.only:
        report = REPORT_DIR / "PS01_CONVERSATION_EVAL.md"
        report.write_text(build_report(results, meta), encoding="utf-8")
        print(f"report: {report}")
    worst = min(per_run) / max(len(results), 1) if per_run else 0.0
    if worst < args.min_pass:
        sys.exit(f"pass rate {worst:.0%} is below --min-pass {args.min_pass:.0%}")


if __name__ == "__main__":
    asyncio.run(main())
