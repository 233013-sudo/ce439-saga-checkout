"""Phase 2 Verification Suite: Idempotency, Semantic Locks, 3% Ambiguous Timeout, Compensation, Crash Recovery."""

import concurrent.futures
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


def get_stock(sku: str = "SKU-PHONE") -> dict:
    _, data = http_json("GET", f"http://127.0.0.1:8001/items/{sku}")
    return data


def main() -> None:
    print("1) Checking service health...")
    for port in (8000, 8001, 8002, 8003):
        code, body = http_json("GET", f"http://127.0.0.1:{port}/health")
        assert code == 200 and body["status"] == "ok", f"Unhealthy port {port}: {body}"
    print("   All 4 services healthy.")

    start_stock = get_stock()["available_qty"]
    print(f"   Starting SKU-PHONE available_qty={start_stock}")

    # Test 1: Normal checkout
    print("2) Testing normal checkout...")
    code, res = http_json(
        "POST",
        "http://127.0.0.1:8000/checkout",
        {"user_id": "u-normal", "sku": "SKU-PHONE", "qty": 1, "amount": 499.99},
        headers={"Idempotency-Key": f"test-normal-{uuid.uuid4().hex}"},
    )
    assert code == 200 and res["status"] == "COMPLETED", f"Normal checkout failed: {code} {res}"
    assert get_stock()["available_qty"] == start_stock - 1
    assert get_stock()["reserved_qty"] == 0
    print(f"   PASS: {res['saga_id']} completed, stock={get_stock()['available_qty']}")

    # Test 2: 50x concurrent duplicate replay on /checkout
    print("3) Testing 50x concurrent duplicate /checkout replay...")
    dup_key = f"test-dup50-{uuid.uuid4().hex}"
    before_dup = get_stock()["available_qty"]

    def _send_dup(_):
        return http_json(
            "POST",
            "http://127.0.0.1:8000/checkout",
            {"user_id": "u-dup", "sku": "SKU-PHONE", "qty": 1, "amount": 499.99},
            headers={"Idempotency-Key": dup_key},
        )

    with concurrent.futures.ThreadPoolExecutor(max_workers=20) as pool:
        results = list(pool.map(_send_dup, range(50)))

    saga_ids = {r[1]["saga_id"] for r in results}
    payment_ids = {r[1]["payment_id"] for r in results}
    assert all(r[0] == 200 and r[1]["status"] == "COMPLETED" for r in results), "Not all 50 returned 200 COMPLETED"
    assert len(saga_ids) == 1, f"Expected 1 saga_id across 50 replays, got {len(saga_ids)}"
    assert len(payment_ids) == 1, f"Expected 1 payment_id across 50 replays, got {len(payment_ids)}"
    assert get_stock()["available_qty"] == before_dup - 1, "Stock decremented more than once!"
    print(f"   PASS: 50 concurrent replays -> 1 saga ({next(iter(saga_ids))}), 1 payment, stock={get_stock()['available_qty']}")

    # Test 3: 50x direct duplicate replay on Payment /charge
    print("4) Testing 50x direct duplicate Payment /charge replay...")
    direct_saga = f"direct-{uuid.uuid4().hex[:10]}"

    def _send_pay(_):
        code, body = 500, {}
        for _ in range(5):
            code, body = http_json(
                "POST",
                "http://127.0.0.1:8002/charge",
                {"saga_id": direct_saga, "user_id": "u-pay", "amount": 99.0},
                headers={"Idempotency-Key": f"{direct_saga}:charge"},
            )
            if code == 200:
                return code, body
        return code, body

    with concurrent.futures.ThreadPoolExecutor(max_workers=20) as pool:
        pay_results = list(pool.map(_send_pay, range(50)))

    assert all(r[0] == 200 for r in pay_results), f"Unexpected status in pay_results: {[r for r in pay_results if r[0] != 200][:3]}"
    direct_pay_ids = {r[1]["payment_id"] for r in pay_results}
    assert len(direct_pay_ids) == 1
    print(f"   PASS: 50 direct /charge calls -> 1 payment ({next(iter(direct_pay_ids))})")

    # Test 4: Ambiguous payment timeout (timeout_after_charge & timeout_before_charge)
    print("5) Testing ambiguous payment timeout recovery (after charge & before charge)...")
    for mode in ("timeout_after_charge", "timeout_before_charge"):
        code, res = http_json(
            "POST",
            "http://127.0.0.1:8000/checkout",
            {"user_id": "u-timeout", "sku": "SKU-PHONE", "qty": 1, "amount": 499.99},
            headers={
                "Idempotency-Key": f"test-{mode}-{uuid.uuid4().hex}",
                "X-Force-Payment-Fault": mode,
            },
        )
        assert code == 200 and res["status"] == "COMPLETED", f"{mode} failed: {code} {res}"
        _, log_rows = http_json("GET", f"http://127.0.0.1:8000/sagas/{res['saga_id']}/log")
        steps = [entry["step"] for entry in log_rows]
        assert "PAYMENT_TIMEOUT_AMBIGUOUS" in steps, f"Expected PAYMENT_TIMEOUT_AMBIGUOUS in {steps}"
        print(f"   PASS ({mode}): saga={res['saga_id']} steps={steps}")

    # Test 5: Shipping failure triggers full compensation (refund + inventory release)
    print("6) Testing shipping failure compensation (refund + release)...")
    before_comp = get_stock()["available_qty"]
    code, res = http_json(
        "POST",
        "http://127.0.0.1:8000/checkout",
        {"user_id": "u-comp", "sku": "SKU-PHONE", "qty": 2, "amount": 999.98},
        headers={
            "Idempotency-Key": f"test-comp-{uuid.uuid4().hex}",
            "X-Force-Shipping-Fault": "fail",
        },
    )
    assert code == 502 and res["status"] == "COMPENSATED", f"Expected COMPENSATED, got {code} {res}"
    assert get_stock()["available_qty"] == before_comp, "Stock was not released on compensation!"
    _, pay_row = http_json("GET", f"http://127.0.0.1:8002/payments/by-saga/{res['saga_id']}")
    assert pay_row["status"] == "REFUNDED", f"Payment not refunded: {pay_row}"
    print(f"   PASS: saga={res['saga_id']} COMPENSATED, payment REFUNDED, stock restored={before_comp}")

    # Test 6: Crash Recovery (kill orchestrator mid-saga right after CHARGE_PAYMENT, then restart)
    print("7) Testing mid-saga orchestrator crash recovery...")
    crash_key = f"test-crash-{uuid.uuid4().hex}"
    before_crash = get_stock()["available_qty"]
    try:
        http_json(
            "POST",
            "http://127.0.0.1:8000/checkout",
            {"user_id": "u-crash", "sku": "SKU-PHONE", "qty": 1, "amount": 499.99},
            headers={
                "Idempotency-Key": crash_key,
                "X-Crash-After-Step": "CHARGE_PAYMENT",
            },
        )
    except Exception:
        pass  # Expected: orchestrator exits mid-request!

    time.sleep(1.5)
    print("   Orchestrator crashed mid-saga as injected; restarting container...")
    subprocess.run(["docker", "compose", "start", "orchestrator"], check=True)

    # Wait for orchestrator health & recovery
    for _ in range(30):
        try:
            code, health = http_json("GET", "http://127.0.0.1:8000/health")
            if code == 200:
                break
        except Exception:
            pass
        time.sleep(0.5)

    # Replay the exact checkout request -> should return recovered COMPLETED saga with 0 duplicate charges!
    time.sleep(2.0)
    code, recovered = http_json(
        "POST",
        "http://127.0.0.1:8000/checkout",
        {"user_id": "u-crash", "sku": "SKU-PHONE", "qty": 1, "amount": 499.99},
        headers={"Idempotency-Key": crash_key},
    )
    assert code == 200 and recovered["status"] == "COMPLETED", f"Crash recovery failed: {code} {recovered}"
    assert get_stock()["available_qty"] == before_crash - 1, "Crash recovery double-decremented stock!"
    _, crash_log = http_json("GET", f"http://127.0.0.1:8000/sagas/{recovered['saga_id']}/log")
    print(f"   PASS: Crashed saga {recovered['saga_id']} recovered to COMPLETED! Steps={[e['step'] for e in crash_log]}")

    print("\nALL PHASE 2 TESTS PASSED SUCCESSFULLY!")


if __name__ == "__main__":
    main()
