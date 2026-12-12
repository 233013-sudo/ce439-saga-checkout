# Phase 0: Failure Model, SLOs, Sizing & Cost Plan

> **Why this comes first:** CE-439 Mandatory Requirements #2, #3, #4, and #8 require these numbers *before* implementation so you can compare your theoretical estimates against real measured results later.

---

## 1. Failure Model (Requirement #2)

### Tolerated Faults
| Fault Type | How the System Handles It |
|---|---|
| **Crash-recovery** (Orchestrator or service crashes mid-saga) | Durable `saga_log` + Transactional `outbox` in PostgreSQL; startup recovery loop resumes incomplete sagas. |
| **Message duplication / replay** (e.g., 50× duplicate requests) | Unique `idempotency_keys` table written atomically in the same local DB transaction as business state. |
| **Message omission / packet loss** | Outbox relay retries unpublished rows with exponential backoff until acknowledged. |
| **Payment gateway 3% timeout / ambiguous charge** | Saga enters `PAYMENT_UNCERTAIN`; queries/retries using the same `Idempotency-Key` before deciding to continue or refund. |
| **Network partition / cross-AZ latency (80–150 ms)** | Per-step HTTP timeouts, outbox retries, and semantic locks (`HELD` / `CONFIRMED` / `RELEASED`) prevent dirty reads or double sells. |
| **Clock skew (up to ±500 ms)** | State transitions use monotonic DB sequence numbers and explicit state machines—never wall-clock timestamps for ordering. |

### Outside the Failure Model (Explicitly Not Tolerated)
- Permanent unrecoverable disk loss on a database container without replication/backups.
- Byzantine / malicious internal microservices forging database rows or responses.
- Simultaneous total loss of all containers across both availability zones.

---

## 2. SLOs & Monthly Error Budget (Requirement #3)

| Metric | Target |
|---|---|
| **Throughput** | 2,000 checkouts/s (target peak under flash sale; compare local vs AWS results) |
| **Latency (p50)** | < 120 ms (cross-AZ) / < 40 ms (single-AZ) |
| **Latency (p99)** | < 400 ms |
| **Latency (p99.9)** | < 900 ms |
| **Availability** | 99.9% monthly |
| **Durability / Correctness** | 0 double charges and 0 oversold items across 1,000,000 orders |

### Monthly Error Budget Calculation
- Minutes in a 30-day month: $30 \times 24 \times 60 = 43{,}200\text{ minutes}$
- Allowed downtime at 99.9% availability ($0.1\%$ error budget):
  $$43{,}200 \times 0.001 = 43.2\text{ minutes/month}$$

---

## 3. Back-of-Envelope Sizing with Little's Law (Requirement #4)

Using **Little's Law**: $L = \lambda W$
- Arrival rate ($\lambda$): $2{,}000\text{ checkouts/s}$
- Expected average checkout duration ($W$):
  - **Local / Same-AZ baseline ($W \approx 0.05\text{ s}$):**
    $$L = 2{,}000 \times 0.05 = 100\text{ concurrent in-flight sagas}$$
  - **Cross-AZ with 100 ms RTT across ~3 RPCs ($W \approx 0.35\text{ s}$):**
    $$L = 2{,}000 \times 0.35 = 700\text{ concurrent in-flight sagas}$$
- **Database write rate estimate:** ~5–6 SQL transactions per checkout across 4 DBs → ~10,000–12,000 TPS aggregate.
- *(After Phase 5 benchmarks, fill in a comparison table here explaining any gap between Little's Law and measured throughput/latency.)*

---

## 4. AWS & Cost Ceiling Plan (Requirement #8: < $40 Total)

- **Development & Fault Testing:** $0.00 (local Docker Compose on Windows/WSL2).
- **Final AWS Deployment Plan (stay well under $40):**
  - **Option A (Free Tier / Minimal):** 2–3× AWS EC2 `t3.small` or `t3.medium` (or `c6i.large` during the 2-hour benchmark window only) across 2 AZs (`us-east-1a`, `us-east-1b`) + **stop/terminate instances immediately after testing**.
  - Example: 2× `t3.medium` ($0.0416/hr) + 1× `c6i.large` ($0.085/hr) running for 15 hours total ≈ **$2.52**.
  - **Reminder:** Always set an AWS Billing Alarm for **$10** before launching EC2 instances.
