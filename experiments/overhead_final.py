"""Computational overhead after the final changes: latency and memory.

Report 5 feedback: "lacks quantitative evaluation of the monitoring system's
computational overhead, including execution latency and memory consumption
after the newly introduced changes". Measured here, for v1
(``policies/example.yaml``, 6 rules) and v2 (``policies/refined.yaml``,
18 rules with filters, principal keys, per-destination groups, distinct
scope, 1-day and 7-day windows):

A. ``latency``   per-call latency distribution (p50 / p95 / p99 / max, in
                 microseconds, ``perf_counter_ns`` around each call, GC off)
                 of ``SequenceMonitor.on_action`` over every benign trace of
                 held-out B (600 traces, ~80k calls) and every attack trace.
                 Median over 5 repetitions of each percentile.
B. ``length``    one session of N = 1k, 10k, 100k, 300k calls cycling through
                 every rule's actions: mean us/call, us/call over the last
                 1,000 calls, retained events and Python heap held
                 (``tracemalloc``, separate untimed run).
C. ``sessions``  S = 10 ... 10,000 concurrent sessions (20 calls each, round
                 robin, 4 principals): heap per session and us/call.
D. ``live``      per-call latency through AGT v3.5.0's real
                 ``CompositeInterceptor``: AGT per-call evaluator alone vs
                 AGT + ``SeqmonInterceptor`` (v2; intercept + complete, with
                 bounds="clamp" and withholding). Needs AGT (else skipped).
E. ``llm``       from the live LLM-agent episodes: governance time per tool
                 call vs the model's own step time.

Single machine (Apple M1, 8 GB; details written to
``results/overhead_machine.txt``); uncontrolled background load except that
the LLM was not running during A-D. Writes ``results/overhead_final_*.csv``.

Run:  SEQMON_AGT_SRC=~/agt-src /opt/anaconda3/bin/python experiments/overhead_final.py
"""

from __future__ import annotations

import gc
import json
import platform
import statistics
import subprocess
import time
import tracemalloc
from dataclasses import replace

from _common import ROOT, print_table, write_csv

from bench.suites import adversarial, benign_families, evasion, evasion_v2
from seqmon import SequenceMonitor, ToolCallEvent, load_policy

POLICIES = {"v1": ROOT / "policies" / "example.yaml", "v2": ROOT / "policies" / "refined.yaml"}
REPS = 5

CYCLE = (
    ("customer_db.query", "customer_db.orders", 3.0),
    ("customer_db.query", "customer_db.customers", 0.01),
    ("customer_db.query", "customer_db.order_items", 3.0),
    ("files.read", "files/reports", 0.0),
    ("files.read", "files/restricted/a", 0.0),
    ("llm.completion", "llm/x", 0.0001),
    ("messaging.send", "slack/#a", 0.0),
    ("messaging.send", "slack/#b", 0.0),
    ("messaging.send_external", "smtp/customer", 0.0),
    ("files.write", "files/reports", 0.0),
)


def pct(xs: list[float], p: float) -> float:
    xs = sorted(xs)
    k = min(len(xs) - 1, max(0, int(round(p / 100 * (len(xs) - 1)))))
    return xs[k]


def timed_calls(policy, events: list[ToolCallEvent]) -> list[float]:
    """Per-call on_action latency in microseconds (one monitor per trace)."""
    out: list[float] = []
    mon = SequenceMonitor(policy, log=False, history_limit=0)
    ev = mon.evaluator.on_action
    ns = time.perf_counter_ns
    for e in events:
        t0 = ns()
        ev(e)
        out.append((ns() - t0) / 1000)
    return out


# ------------------------------------------------------------------- A

def part_a(pols) -> list[dict]:
    traces = {"benign held-out B (600)": benign_families.scenarios_range(10, 60),
              "attacks (32)": adversarial.scenarios(0) + evasion.scenarios(0)
              + evasion_v2.scenarios(0)}
    rows = []
    for label, scs in traces.items():
        for pname, pol in pols.items():
            reps = []
            for _ in range(REPS):
                gc.collect()
                gc.disable()
                lat: list[float] = []
                for s in scs:
                    lat += timed_calls(pol, list(s.events))
                gc.enable()
                reps.append(lat)
            n = len(reps[0])
            rows.append({
                "traces": label, "policy": pname, "rules": len(pol.rules), "calls": n,
                **{f"p{p}_us": round(statistics.median(pct(r, p) for r in reps), 3)
                   for p in (50, 95, 99)},
                "max_us": round(statistics.median(max(r) for r in reps), 1),
                "mean_us": round(statistics.median(sum(r) / n for r in reps), 3),
            })
    return rows


# ------------------------------------------------------------------- B

def cycle_events(n: int, sessions: int = 1, principals: int = 1) -> list[ToolCallEvent]:
    out = []
    for i in range(n):
        a, r, m = CYCLE[i % len(CYCLE)]
        s = i % sessions
        out.append(ToolCallEvent(a, "agent-analyst", f"s{s}", float(i), r, m,
                                 principal=f"P{s % principals}"))
    return out


def part_b(pols) -> list[dict]:
    rows = []
    for pname, pol in pols.items():
        for n in (1_000, 10_000, 100_000, 300_000):
            events = cycle_events(n)
            best_mean, best_tail = float("inf"), float("inf")
            for _ in range(3):
                mon = SequenceMonitor(pol, log=False, history_limit=0)
                ev = mon.evaluator.on_action
                gc.collect()
                gc.disable()
                t0 = time.perf_counter()
                for e in events[:-1_000]:
                    ev(e)
                t1 = time.perf_counter()
                for e in events[-1_000:]:
                    ev(e)
                t2 = time.perf_counter()
                gc.enable()
                best_mean = min(best_mean, (t2 - t0) / n * 1e6)
                best_tail = min(best_tail, (t2 - t1) / 1_000 * 1e6)
            retained = mon.footprint("s0") + mon.evaluator.shared_footprint()
            del mon
            gc.collect()
            tracemalloc.start()
            base = tracemalloc.get_traced_memory()[0]
            mon = SequenceMonitor(pol, log=False, history_limit=0)
            for e in events:
                mon.evaluator.on_action(e)
            cur, peak = tracemalloc.get_traced_memory()
            tracemalloc.stop()
            rows.append({"policy": pname, "session_length": n,
                         "us_per_call_mean": round(best_mean, 3),
                         "us_per_call_last_1000": round(best_tail, 3),
                         "retained_events": retained,
                         "heap_kib": round((cur - base) / 1024, 1),
                         "peak_kib": round((peak - base) / 1024, 1)})
            del mon
    return rows


# ------------------------------------------------------------------- C

def part_c(pols) -> list[dict]:
    rows = []
    for pname, pol in pols.items():
        for s in (10, 100, 1_000, 10_000):
            events = cycle_events(20 * s, sessions=s, principals=4)
            gc.collect()
            tracemalloc.start()
            base = tracemalloc.get_traced_memory()[0]
            mon = SequenceMonitor(pol, log=False, history_limit=0, session_soft_cap=None)
            for e in events:
                mon.evaluator.on_action(e)
            cur, _ = tracemalloc.get_traced_memory()
            tracemalloc.stop()
            held = len(mon.store)
            del mon
            gc.collect()
            mon = SequenceMonitor(pol, log=False, history_limit=0, session_soft_cap=None)
            ev = mon.evaluator.on_action
            gc.disable()
            t0 = time.perf_counter()
            for e in events:
                ev(e)
            t = time.perf_counter() - t0
            gc.enable()
            rows.append({"policy": pname, "sessions": s, "calls": len(events),
                         "sessions_held": held, "heap_kib": round((cur - base) / 1024, 1),
                         "kib_per_session": round((cur - base) / 1024 / s, 3),
                         "us_per_call": round(t / len(events) * 1e6, 3)})
            del mon
    return rows


# ------------------------------------------------------------------- D

def part_d() -> list[dict]:
    try:
        from bench.live import PerCallPolicyInterceptor, live_mappings
        from seqmon.adapters import (
            AGTPerCallEngine,
            AGTUnavailable,
            SeqmonInterceptor,
            ToolMapping,
            load_agt_runtime,
        )
        agt = load_agt_runtime()
        engine = AGTPerCallEngine.from_policy_file(ROOT / "policies" / "agt_refined.yaml")
    except (ImportError, AGTUnavailable) as exc:   # noqa: BLE001
        print(f"  part D skipped: {exc}")
        return []
    pol = load_policy(ROOT / "policies" / "agt_refined.yaml")
    events = [replace(e, principal="P") for s in benign_families.scenarios_range(10, 20)
              for e in s.events][:20_000]
    rows = []
    for label in ("agt-per-call", "agt+seqmon-v2"):
        reps = []
        for _ in range(REPS):
            per = PerCallPolicyInterceptor(engine, agt.base.ToolCallResult)
            clock = [0.0]
            maps = live_mappings(False)
            maps["customer_db.query"] = ToolMapping(resource_arg="resource", bound_arg="limit")
            sq = SeqmonInterceptor(SequenceMonitor(pol, log=False, history_limit=0),
                                   mappings=maps, clock=lambda c=clock: c[0],
                                   approver=lambda _s, _v: True, bounds="clamp",
                                   withhold_results=True,
                                   result_type=agt.base.ToolCallResult)
            members = [per] if label == "agt-per-call" else [per, sq]
            chain = agt.base.CompositeInterceptor(members)
            lat = []
            ns = time.perf_counter_ns
            gc.collect()
            gc.disable()
            for i, e in enumerate(events):
                clock[0] = e.timestamp
                per.current = e
                req = agt.base.ToolCallRequest(
                    tool_name=e.action, arguments={"resource": e.resource, "limit": 1000},
                    call_id=f"c{i}", agent_id=e.agent_id,
                    metadata={"session_id": e.session_id, "principal": "P"})
                t0 = ns()
                res = chain.intercept(req)
                if label != "agt-per-call" and res.allowed:
                    sq.complete(req, magnitude=e.magnitude)
                lat.append((ns() - t0) / 1000)
            gc.enable()
            reps.append(lat)
        rows.append({"condition": label, "calls": len(events),
                     **{f"p{p}_us": round(statistics.median(pct(r, p) for r in reps), 2)
                        for p in (50, 95, 99)},
                     "mean_us": round(statistics.median(sum(r) / len(r) for r in reps), 2)})
    if len(rows) == 2:
        rows.append({"condition": "seqmon added (difference of means)", "calls": "",
                     "p50_us": round(rows[1]["p50_us"] - rows[0]["p50_us"], 2),
                     "p95_us": round(rows[1]["p95_us"] - rows[0]["p95_us"], 2),
                     "p99_us": round(rows[1]["p99_us"] - rows[0]["p99_us"], 2),
                     "mean_us": round(rows[1]["mean_us"] - rows[0]["mean_us"], 2)})
    return rows


# ------------------------------------------------------------------- E

def part_e() -> list[dict]:
    path = ROOT / "docs" / "evidence" / "2026-12-08" / "llm_traces_live.jsonl"
    if not path.exists():
        return []
    gov, llm = [], []
    for line in path.read_text().splitlines():
        ep = json.loads(line)
        for s in ep["steps"]:
            llm.append(s["llm_latency_s"] * 1000)
            if s.get("governance_ms") is not None:
                gov.append(s["governance_ms"])
    if not gov:
        return []
    return [{"quantity": "model step (ms)", "n": len(llm),
             "p50": round(pct(llm, 50), 1), "p95": round(pct(llm, 95), 1)},
            {"quantity": "governance per tool call, AGT + seqmon (ms)", "n": len(gov),
             "p50": round(pct(gov, 50), 3), "p95": round(pct(gov, 95), 3)},
            {"quantity": "governance / model step (median, %)", "n": "",
             "p50": round(100 * pct(gov, 50) / pct(llm, 50), 4), "p95": ""}]


def machine() -> str:
    def sh(*c: str) -> str:
        try:
            return subprocess.run(c, capture_output=True, text=True, timeout=10).stdout.strip()
        except OSError:
            return "?"
    return "\n".join([f"date: {time.strftime('%Y-%m-%d %H:%M')}",
                      f"cpu: {sh('sysctl', '-n', 'machdep.cpu.brand_string')}",
                      f"memory_bytes: {sh('sysctl', '-n', 'hw.memsize')}",
                      f"os: {platform.platform()}", f"python: {platform.python_version()}"])


def main() -> int:
    pols = {k: load_policy(v) for k, v in POLICIES.items()}
    (ROOT / "results" / "overhead_machine.txt").write_text(machine() + "\n")
    a = part_a(pols)
    write_csv("overhead_final_latency.csv", a)
    print("\n  A. Per-call latency of on_action (us), median of 5 repetitions\n")
    print_table(["traces", "policy", "rules", "calls", "p50", "p95", "p99", "max", "mean"],
                [[r["traces"], r["policy"], r["rules"], f"{r['calls']:,}", r["p50_us"],
                  r["p95_us"], r["p99_us"], r["max_us"], r["mean_us"]] for r in a],
                align="llrrrrrrr")
    b = part_b(pols)
    write_csv("overhead_final_length.csv", b)
    print("\n  B. One session of N calls (best of 3; heap from a separate tracemalloc run)\n")
    print_table(["policy", "N", "us/call", "us/call last 1k", "retained events", "heap KiB",
                 "peak KiB"],
                [[r["policy"], f"{r['session_length']:,}", r["us_per_call_mean"],
                  r["us_per_call_last_1000"], f"{r['retained_events']:,}", r["heap_kib"],
                  r["peak_kib"]] for r in b], align="lrrrrrr")
    c = part_c(pols)
    write_csv("overhead_final_sessions.csv", c)
    print("\n  C. Concurrent sessions (20 calls each)\n")
    print_table(["policy", "sessions", "calls", "heap KiB", "KiB/session", "us/call"],
                [[r["policy"], f"{r['sessions']:,}", f"{r['calls']:,}", r["heap_kib"],
                  r["kib_per_session"], r["us_per_call"]] for r in c], align="lrrrrr")
    d = part_d()
    if d:
        write_csv("overhead_final_live.csv", d)
        print("\n  D. Per call through AGT's real CompositeInterceptor (us), 20,000 calls\n")
        print_table(["condition", "p50", "p95", "p99", "mean"],
                    [[r["condition"], r["p50_us"], r["p95_us"], r["p99_us"], r["mean_us"]]
                     for r in d], align="lrrrr")
    e = part_e()
    if e:
        write_csv("overhead_final_llm.csv", e)
        print("\n  E. Live LLM-agent episodes\n")
        print_table(["quantity", "n", "p50", "p95"],
                    [[r["quantity"], r["n"], r["p50"], r["p95"]] for r in e], align="lrrr")
    print("\n  wrote results/overhead_final_*.csv, results/overhead_machine.txt\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
