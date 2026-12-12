# Live Viva Fault Commands Cheat Sheet (Copy & Paste in PowerShell)

Every command below works **live against your running Docker containers** (locally or on AWS EC2).

---

## 0. Start System & Verify Health
```powershell
cd "C:\Users\Hp\.gemini\antigravity\scratch\saga-checkout-cep"
docker compose up -d
python scripts/netem.py apply 55 10 0
python scripts/check_invariants.py
```

---

## 1. Hidden Viva Fault: Kill Orchestrator Mid-Saga + Replay 50 Times
Send a checkout that crashes the Orchestrator **right after Payment succeeds**, replay the same request **50 times**, restart Orchestrator, and prove **0 double charges & 0 oversells**:

```powershell
$key = "viva-demo-" + [guid]::NewGuid().ToString("N")

# A) Trigger checkout with crash right after CHARGE_PAYMENT (simulates kill mid-saga)
try {
  Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/checkout `
    -ContentType "application/json" `
    -Headers @{ "Idempotency-Key" = $key; "X-Crash-After-Step" = "CHARGE_PAYMENT" } `
    -Body '{"user_id":"viva-1","sku":"SKU-PHONE","qty":1,"amount":499.99}'
} catch { "Orchestrator crashed mid-saga as expected!" }

# B) Confirm orchestrator container is stopped
docker ps -a --filter "name=orchestrator"

# C) Restart orchestrator -> startup crash recovery resumes from durable saga_log + outbox
docker start saga-checkout-cep-orchestrator-1
Start-Sleep -Seconds 3
python scripts/netem.py apply 55 10 0

# D) Replay the exact same checkout message 50 times -> returns SAME saga_id & payment_id!
1..50 | ForEach-Object {
  (Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/checkout `
    -ContentType "application/json" `
    -Headers @{ "Idempotency-Key" = $key } `
    -Body '{"user_id":"viva-1","sku":"SKU-PHONE","qty":1,"amount":499.99}').payment_id
} | Sort-Object -Unique

# E) Prove database invariants (0 double charges, 0 negative stock, 0 stuck sagas)
python scripts/check_invariants.py
```

*(You can also kill the container manually at any time with `docker kill saga-checkout-cep-orchestrator-1` and restart with `docker start saga-checkout-cep-orchestrator-1`.)*

---

## 2. Fault: Ambiguous 3% Payment Gateway Timeout (Charged-After-Timeout)
```powershell
$key = "viva-timeout-" + [guid]::NewGuid().ToString("N")
$res = Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/checkout `
  -ContentType "application/json" `
  -Headers @{ "Idempotency-Key" = $key; "X-Force-Payment-Fault" = "timeout_after_charge" } `
  -Body '{"user_id":"viva-2","sku":"SKU-PHONE","qty":1,"amount":499.99}'
$res | ConvertTo-Json -Compress
Invoke-RestMethod ("http://127.0.0.1:8000/sagas/" + $res.saga_id + "/log") | Select-Object step, status
```
*Shows `PAYMENT_TIMEOUT_AMBIGUOUS` → `PAYMENT_RECONCILED_CHARGED` → `SAGA_COMPLETED` with 0 double charges!*

---

## 3. Fault: Shipping Failure (Full Compensation: Refund + Inventory Release)
```powershell
$key = "viva-comp-" + [guid]::NewGuid().ToString("N")
try {
  Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/checkout `
    -ContentType "application/json" `
    -Headers @{ "Idempotency-Key" = $key; "X-Force-Shipping-Fault" = "fail" } `
    -Body '{"user_id":"viva-3","sku":"SKU-PHONE","qty":1,"amount":499.99}'
} catch {
  $_.ErrorDetails.Message
}
```

---

## 4. Fault: Network Delay (80–150 ms RTT) & 5% Packet Loss (`tc netem`)
```powershell
# Apply 55ms±10ms one-way (~110ms RTT) + 5% packet loss
python scripts/netem.py apply 55 10 5
python scripts/netem.py status

# Verify RTT from AZ-1 (orchestrator) to AZ-2 (payment)
docker exec saga-checkout-cep-orchestrator-1 ping -c 4 172.28.10.12

# Restore normal 0% loss (keep 110ms cross-AZ RTT)
python scripts/netem.py apply 55 10 0
```

---

## 5. Run Full Correctness Proof & Observability Check
- **Property-Based Proof (10,120 cases):**
  `docker run --rm --entrypoint pytest saga-checkout-cep-orchestrator:latest -v --hypothesis-show-statistics`
- **Jaeger Distributed Tracing UI:** `http://127.0.0.1:16686`
- **Prometheus Metrics UI:** `http://127.0.0.1:9090`
