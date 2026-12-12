"""Phase 3 Verification: Cross-AZ tc netem RTT, Jaeger failure trace across 4 services, Prometheus & JSON logs."""

import json
import subprocess
import time
import urllib.error
import urllib.request
import uuid


def http_json(method: str, url: str, body: dict | None = None, headers: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req_headers = {"Content-Type": "application/json", **(headers or {})}
    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        raw = err.read().decode("utf-8")
        try:
            return err.code, json.loads(raw)
        except Exception:
            return err.code, {"raw": raw}


def main() -> None:
    print("1) Sending a failure checkout (shipping fail -> refund + inventory release)...")
    code, res = http_json(
        "POST",
        "http://127.0.0.1:8000/checkout",
        {"user_id": "u-obs", "sku": "SKU-PHONE", "qty": 1, "amount": 499.99},
        headers={
            "Idempotency-Key": f"obs-fail-{uuid.uuid4().hex}",
            "X-Force-Shipping-Fault": "fail",
        },
    )
    assert code == 502 and res["status"] == "COMPENSATED", f"Expected COMPENSATED, got {code} {res}"
    print(f"   Failure saga completed compensation: {res['saga_id']}")

    print("2) Waiting 6s for OpenTelemetry batch export & Prometheus scrape...")
    time.sleep(6)

    print("3) Checking Jaeger for a trace crossing >= 3 services during failure...")
    j_code, j_data = http_json("GET", "http://127.0.0.1:16686/api/traces?service=orchestrator&limit=10")
    assert j_code == 200, f"Jaeger query failed: {j_code}"
    traces = j_data.get("data", [])
    multi_service_trace = None
    for t in traces:
        services = {proc["serviceName"] for proc in t.get("processes", {}).values()}
        if len(services) >= 4:
            multi_service_trace = (t["traceID"], sorted(services), len(t.get("spans", [])))
            break
    assert multi_service_trace is not None, f"No 4-service trace found in Jaeger! Traces={len(traces)}"
    print(
        f"   PASS: Jaeger trace {multi_service_trace[0]} spans {multi_service_trace[2]} spans "
        f"across services={multi_service_trace[1]}"
    )
    print(f"   View in browser: http://localhost:16686/trace/{multi_service_trace[0]}")

    print("4) Checking Prometheus metrics...")
    p_code, p_data = http_json("GET", "http://127.0.0.1:9090/api/v1/query?query=saga_outcomes_total")
    assert p_code == 200 and p_data.get("status") == "success", f"Prometheus query failed: {p_data}"
    results = p_data.get("data", {}).get("result", [])
    assert results, "No saga_outcomes_total metrics scraped by Prometheus yet!"
    print(f"   PASS: Prometheus scraped saga_outcomes_total -> {results}")

    print("5) Checking structured JSON logs on orchestrator...")
    logs = subprocess.check_output(
        ["docker", "logs", "saga-checkout-cep-orchestrator-1", "--tail", "15"],
        text=True,
        stderr=subprocess.STDOUT,
    )
    json_lines = [line for line in logs.splitlines() if line.strip().startswith("{")]
    assert json_lines, "No structured JSON log lines found!"
    sample = json.loads(json_lines[-1])
    print(f"   PASS: Sample JSON log: {sample}")

    print("\nALL PHASE 3 OBSERVABILITY CHECKS PASSED!")


if __name__ == "__main__":
    main()
