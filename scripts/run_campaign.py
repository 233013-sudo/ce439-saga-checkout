"""
Phase 5 Fault-Injection Campaign & Orchestration vs. Choreography Benchmark.

Meets CE-439 Mandatory Requirements #4 & #6 and Topic 1 comparison:
  - >= 6 distinct fault types, each executed 5 times (35 runs total incl. baseline)
  - Reports p50, p99, p99.9 latency, throughput, and 95% t-confidence intervals
  - Benchmarks Orchestration vs. Choreography under identical cross-AZ conditions
  - Verifies 0 double charges and 0 oversells directly against PostgreSQL
"""

from __future__ import annotations

import concurrent.futures
import csv
import json
import math
import os
import statistics
import subprocess
import time
import urllib.error
import urllib.request
import uuid

from check_invariants import check_all

T_CRIT_DF4 = 2.7764  # 95% two-sided Student's t critical value for n=5 (df=4)
BASE_URL = "http://127.0.0.1:8000"


def http_json(method: str, url: str, body: dict | None = None, headers: dict | None = None, timeout: float = 15.0) -> tuple[int, dict, float]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req_headers = {"Content-Type": "application/json", **(headers or {})}
    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            return resp.status, json.loads(resp.read().decode("utf-8")), elapsed_ms
    except urllib.error.HTTPError as err:
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        raw = err.read().decode("utf-8")
        try:
            return err.code, json.loads(raw), elapsed_ms
        except Exception:
            return err.code, {"raw": raw}, elapsed_ms
    except Exception as exc:
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        return 0, {"error": str(exc)}, elapsed_ms


def percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = (len(sorted_vals) - 1) * (pct / 100.0)
    lo = math.floor(idx)
    hi = math.ceil(idx)
    if lo == hi:
        return sorted_vals[lo]
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (idx - lo)


def ci95(samples: list[float]) -> tuple[float, float, float]:
    mean = statistics.mean(samples)
    if len(samples) < 2:
        return mean, mean, mean
    sd = statistics.stdev(samples)
    margin = T_CRIT_DF4 * (sd / math.sqrt(len(samples)))
    return mean, mean - margin, mean + margin


def wait_orchestrator_healthy() -> None:
    for _ in range(40):
        code, body, _ = http_json("GET", f"{BASE_URL}/health", timeout=2.0)
        if code == 200 and body.get("status") == "ok":
            return
        time.sleep(0.25)
    raise RuntimeError("Orchestrator did not become healthy in time")


def run_batch(
    endpoint: str,
    n_requests: int,
    concurrency: int,
    extra_headers_fn=None,
) -> dict:
    latencies: list[float] = []
    ok_count = 0
    comp_count = 0
    err_count = 0

    def _one(i: int):
        headers = {"Idempotency-Key": f"camp-{uuid.uuid4().hex}"}
        if extra_headers_fn:
            headers.update(extra_headers_fn(i))
        return http_json(
            "POST",
            f"{BASE_URL}{endpoint}",
            {"user_id": f"u-{i}", "sku": "SKU-PHONE", "qty": 1, "amount": 499.99},
            headers=headers,
        )

    t_start = time.perf_counter()
    with concurrent.futures.ThreadPoolExecutor(max_workers=concurrency) as pool:
        for code, body, ms in pool.map(_one, range(n_requests)):
            latencies.append(ms)
            if code == 200 and body.get("status") == "COMPLETED":
                ok_count += 1
            elif body.get("status") == "COMPENSATED":
                comp_count += 1
            else:
                err_count += 1
    total_sec = time.perf_counter() - t_start

    latencies.sort()
    return {
        "n": n_requests,
        "ok": ok_count,
        "compensated": comp_count,
        "errors": err_count,
        "duration_s": total_sec,
        "throughput_rps": n_requests / total_sec if total_sec > 0 else 0.0,
        "p50_ms": percentile(latencies, 50.0),
        "p99_ms": percentile(latencies, 99.0),
        "p99_9_ms": percentile(latencies, 99.9),
    }


def run_50x_duplicate_storm(n_orders: int = 10) -> dict:
    latencies: list[float] = []
    keys = [f"storm-{uuid.uuid4().hex}" for _ in range(n_orders)]
    t_start = time.perf_counter()

    def _fire(idx: int):
        key = keys[idx % n_orders]
        return http_json(
            "POST",
            f"{BASE_URL}/checkout",
            {"user_id": "u-storm", "sku": "SKU-PHONE", "qty": 1, "amount": 499.99},
            headers={"Idempotency-Key": key},
        )

    with concurrent.futures.ThreadPoolExecutor(max_workers=25) as pool:
        results = list(pool.map(_fire, range(n_orders * 50)))

    total_sec = time.perf_counter() - t_start
    ok_count = 0
    for code, body, ms in results:
        latencies.append(ms)
        if code == 200 and body.get("status") == "COMPLETED":
            ok_count += 1
    latencies.sort()
    return {
        "n": len(results),
        "ok": ok_count,
        "compensated": 0,
        "errors": len(results) - ok_count,
        "duration_s": total_sec,
        "throughput_rps": len(results) / total_sec,
        "p50_ms": percentile(latencies, 50.0),
        "p99_ms": percentile(latencies, 99.0),
        "p99_9_ms": percentile(latencies, 99.9),
    }


def run_live_crash_recovery(n_inflight: int = 15) -> dict:
    keys = [f"crash-{uuid.uuid4().hex}" for _ in range(n_inflight)]

    def _send(key: str):
        return http_json(
            "POST",
            f"{BASE_URL}/checkout",
            {"user_id": "u-crash", "sku": "SKU-PHONE", "qty": 1, "amount": 499.99},
            headers={"Idempotency-Key": key},
            timeout=10.0,
        )

    t_start = time.perf_counter()
    pool = concurrent.futures.ThreadPoolExecutor(max_workers=n_inflight)
    futures = [pool.submit(_send, k) for k in keys]
    time.sleep(0.18)  # Kill orchestrator right while sagas are crossing AZ-2!
    subprocess.run(["docker", "kill", "saga-checkout-cep-orchestrator-1"], check=True, stdout=subprocess.DEVNULL)
    for f in futures:
        f.result()
    pool.shutdown()

    time.sleep(0.6)
    subprocess.run(["docker", "start", "saga-checkout-cep-orchestrator-1"], check=True, stdout=subprocess.DEVNULL)
    wait_orchestrator_healthy()
    subprocess.run(["python", "scripts/netem.py", "apply", "55", "10"], check=True, stdout=subprocess.DEVNULL)
    time.sleep(1.0)  # Give startup crash recovery loop a moment to finish in-flight outbox rows

    latencies: list[float] = []
    ok_count = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=n_inflight) as rpool:
        for code, body, ms in rpool.map(_send, keys):
            latencies.append(ms)
            if code == 200 and body.get("status") == "COMPLETED":
                ok_count += 1
    total_sec = time.perf_counter() - t_start
    latencies.sort()
    return {
        "n": n_inflight,
        "ok": ok_count,
        "compensated": 0,
        "errors": n_inflight - ok_count,
        "duration_s": total_sec,
        "throughput_rps": n_inflight / total_sec,
        "p50_ms": percentile(latencies, 50.0),
        "p99_ms": percentile(latencies, 99.0),
        "p99_9_ms": percentile(latencies, 99.9),
    }


def summarize_runs(name: str, runs: list[dict], invariants: dict) -> dict:
    p50_m, p50_lo, p50_hi = ci95([r["p50_ms"] for r in runs])
    p99_m, p99_lo, p99_hi = ci95([r["p99_ms"] for r in runs])
    p999_m, p999_lo, p999_hi = ci95([r["p99_9_ms"] for r in runs])
    rps_m, rps_lo, rps_hi = ci95([r["throughput_rps"] for r in runs])
    return {
        "scenario": name,
        "runs": len(runs),
        "p50_ms_mean": round(p50_m, 2),
        "p50_ci95": [round(p50_lo, 2), round(p50_hi, 2)],
        "p99_ms_mean": round(p99_m, 2),
        "p99_ci95": [round(p99_lo, 2), round(p99_hi, 2)],
        "p99_9_ms_mean": round(p999_m, 2),
        "p99_9_ci95": [round(p999_lo, 2), round(p999_hi, 2)],
        "throughput_rps_mean": round(rps_m, 2),
        "throughput_ci95": [round(rps_lo, 2), round(rps_hi, 2)],
        "double_charges": invariants["double_charges"],
        "negative_stock_rows": invariants["negative_stock_rows"],
        "leaked_semantic_locks": invariants["leaked_semantic_locks"],
        "raw_runs": runs,
    }


def main() -> None:
    os.makedirs("results", exist_ok=True)
    wait_orchestrator_healthy()

    print("Restocking SKU-PHONE with 50,000 units for campaign...")
    http_json("POST", "http://127.0.0.1:8001/admin/restock", {"sku": "SKU-PHONE", "qty": 50000})

    scenarios = []

    def execute_scenario(label: str, netem_args: list[str], fn) -> None:
        print(f"\n=== Running scenario: {label} (5 runs) ===")
        subprocess.run(["python", "scripts/netem.py", *netem_args], check=True, stdout=subprocess.DEVNULL)
        runs = []
        for idx in range(5):
            r = fn()
            runs.append(r)
            print(
                f"  Run {idx+1}/5: rps={r['throughput_rps']:.1f} p50={r['p50_ms']:.1f}ms "
                f"p99={r['p99_ms']:.1f}ms p99.9={r['p99_9_ms']:.1f}ms ok={r['ok']}/{r['n']}"
            )
        time.sleep(0.5)
        inv = check_all()
        assert inv["double_charges"] == 0 and inv["negative_stock_rows"] == 0 and inv["leaked_semantic_locks"] == 0
        scenarios.append(summarize_runs(label, runs, inv))

    # Baseline + 6 Required Fault Types
    execute_scenario("0_baseline_same_az", ["clear"], lambda: run_batch("/checkout", 60, 20))
    execute_scenario("1_fault_cross_az_netem_110ms", ["apply", "55", "10", "0"], lambda: run_batch("/checkout", 60, 20))
    execute_scenario("2_fault_cross_az_packet_loss_5pct", ["apply", "55", "10", "5"], lambda: run_batch("/checkout", 50, 20))
    execute_scenario(
        "3_fault_ambiguous_payment_timeout",
        ["apply", "55", "10", "0"],
        lambda: run_batch(
            "/checkout",
            50,
            15,
            extra_headers_fn=lambda i: {"X-Force-Payment-Fault": "timeout_after_charge"} if i % 5 == 0 else {},
        ),
    )
    execute_scenario("4_fault_orchestrator_kill_recovery", ["apply", "55", "10", "0"], lambda: run_live_crash_recovery(15))
    execute_scenario("5_fault_50x_duplicate_replay_storm", ["apply", "55", "10", "0"], lambda: run_50x_duplicate_storm(10))
    execute_scenario("6_fault_20x_traffic_spike", ["apply", "55", "10", "0"], lambda: run_batch("/checkout", 160, 40))

    # Orchestration vs. Choreography Comparison under identical cross-AZ + 3% timeout conditions
    execute_scenario("cmp_orchestration_cross_az", ["apply", "55", "10", "0"], lambda: run_batch("/checkout", 60, 20))
    execute_scenario("cmp_choreography_cross_az", ["apply", "55", "10", "0"], lambda: run_batch("/choreography/checkout", 60, 20))

    with open("results/campaign_report.json", "w", encoding="utf-8") as f:
        json.dump(scenarios, f, indent=2)

    with open("results/campaign_summary.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow([
            "scenario", "runs",
            "p50_ms_mean", "p50_ci95_lo", "p50_ci95_hi",
            "p99_ms_mean", "p99_ci95_lo", "p99_ci95_hi",
            "p99_9_ms_mean", "p99_9_ci95_lo", "p99_9_ci95_hi",
            "throughput_rps_mean", "rps_ci95_lo", "rps_ci95_hi",
            "double_charges", "negative_stock_rows", "leaked_semantic_locks",
        ])
        for s in scenarios:
            writer.writerow([
                s["scenario"], s["runs"],
                s["p50_ms_mean"], s["p50_ci95"][0], s["p50_ci95"][1],
                s["p99_ms_mean"], s["p99_ci95"][0], s["p99_ci95"][1],
                s["p99_9_ms_mean"], s["p99_9_ci95"][0], s["p99_9_ci95"][1],
                s["throughput_rps_mean"], s["throughput_ci95"][0], s["throughput_ci95"][1],
                s["double_charges"], s["negative_stock_rows"], s["leaked_semantic_locks"],
            ])

    print("\n=== CAMPAIGN COMPLETE! Results saved to results/campaign_summary.csv & results/campaign_report.json ===")


if __name__ == "__main__":
    main()
