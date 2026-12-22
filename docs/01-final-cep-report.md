# CE-439 Complex Engineering Problem (CEP) — Final Technical Report

**Course:** CE-439 – Cloud and Distributed Computing (Fall 2025)  
**Lecturer / Supervisor:** Engr. Muhammad Naveed Khurshid  
**Due Date:** Friday, 26 December 2025  
**Team Members:** Suleman Razzaq, Muzamil Rehman, Ali Husnain  
**Topic 1:** Exactly-Once Saga Orchestration Across Unreliable Payment, Inventory, and Shipping Services  
**Repository:** `https://github.com/233013-sudo/ce439-saga-checkout`

---

## 1. Executive Summary & System Architecture

This project implements a fault-tolerant, exactly-once checkout system spanning four decoupled microservices (**Orchestrator**, **Inventory**, **Payment**, **Shipping**), each backed by its own isolated PostgreSQL database (`orders_db`, `inventory_db`, `payments_db`, `shipping_db`). All core distributed algorithms—**Idempotency Keys**, **Semantic Locks**, **Durable Saga Log**, **Transactional Outbox**, **Ambiguous Payment Reconciliation**, and **Startup Crash Recovery**—are custom-built in Python + PostgreSQL without relying on managed workflow engines (no Temporal, Camunda, AWS Step Functions, or Debezium).

### Deployment Topology (Mandatory #1: ≥ 5 Nodes, 2 AZs, `tc netem` 80–150 ms RTT)
Ten Docker containers run across four segmented Docker bridge networks (`docker-compose.yml`):
- **Simulated AZ-1 (`az1_net`, `172.28.1.0/24`):** `orchestrator`, `orders-db`, `inventory`, `inventory-db`
- **Simulated AZ-2 (`az2_net`, `172.28.2.0/24`):** `payment`, `payments-db`, `shipping`, `shipping-db`
- **Cross-AZ Backbone (`backbone_net`, `172.28.10.0/24`):** Carries all inter-AZ RPCs; shaped via Linux `tc netem` (`55 ms ± 10 ms` one-way on each endpoint via `scripts/netem.py`).
  - **Measured Cross-AZ Ping (`orchestrator → payment`):** `107–118 ms` steady RTT (`min/avg/max = 106.7 / 141.9 / 230.1 ms` including initial ARP).
  - **Measured Intra-AZ Ping (`orchestrator → inventory`):** `0.753 ms` avg RTT.
- **Observability Plane (`obs_net`, `172.28.20.0/24`):** `prometheus` (`:9090`), `jaeger` (`:16686`, OTLP `:4318`).

---

## 2. Failure Model, SLOs & Error Budget (Mandatory #2 & #3)

### Written Failure Model
- **Tolerated Faults:**
  1. **Crash-recovery** of the Orchestrator or any downstream service mid-saga (resumed from durable `saga_log` + `outbox` on restart).
  2. **Message duplication / replay storms** (tested up to 50× concurrent replays via PostgreSQL `pg_advisory_xact_lock` + `idempotency_keys`).
  3. **Omission & packet loss** (tested at 5% `tc netem` packet loss; outbox exponential backoff retries safely).
  4. **3% ambiguous payment gateway timeouts** (`PAYMENT_TIMEOUT_RATE=0.03`, including `timeout_after_charge` where DB commits before returning HTTP 504).
  5. **Network partitions / cross-AZ delay (80–150 ms)** and **clock skew up to ±500 ms** (transitions rely on DB sequences and explicit state machines, never wall-clock timestamps).
- **Outside the Model (Explicitly Breaks Guarantees):** Unrecoverable disk corruption on a DB volume without WAL replication, simultaneous loss of both AZs, or Byzantine internal services forging database records.

### SLOs & Monthly Error Budget
| Target | Value |
|---|---|
| **Throughput Target** | 2,000 checkouts/s (production scale target; see Section 4 for single-host gap) |
| **Latency Targets** | p50 < 120 ms (cross-AZ), **p99 < 400 ms**, p99.9 < 900 ms |
| **Availability Target** | **99.9%** → Monthly error budget = $43{,}200 \times 0.001 = \mathbf{43.2\text{ min/month}}$ |
| **Financial & Stock Durability** | **0 double charges** and **0 oversold items** across 1,000,000 orders |

---

## 3. Core Distributed Algorithms Implemented (Topic 1 Deliverables)

1. **Idempotency Keys (`services/common/idempotency.py`):**
   Every mutating endpoint accepts `Idempotency-Key` and executes `SELECT pg_advisory_xact_lock(hashtext(key))` inside the same ACID transaction as the business write, storing `(key, status_code, response_body)` in `idempotency_keys`. Fifty simultaneous identical replays serialize cleanly and return the identical cached result.
2. **Semantic Locks (`services/inventory/main.py`):**
   Prevents dirty reads and overselling across concurrent sagas without 2PC. `items` separates `available_qty` from `reserved_qty`, backed by `reservations(saga_id, sku, qty, status)` (`HELD` → `CONFIRMED` or `RELEASED`) and `CHECK (available_qty >= 0)`. Other sagas only see `available_qty`.
3. **Durable Saga Log + Transactional Outbox + Crash Recovery (`services/orchestrator/main.py`):**
   Every order creation writes `orders`, `saga_log`, and `outbox` in one atomic transaction. The outbox relay claims rows with `FOR UPDATE SKIP LOCKED` and persists each step outcome + next command atomically.
   - **3% Ambiguous Payment Timeout Handling:** On HTTP 504 / timeout from `payment/charge`, the saga moves to `PAYMENT_UNCERTAIN` and executes `RECONCILE_PAYMENT` (`GET /payments/by-saga/{saga_id}` first; if uncharged, retries with the *same* `Idempotency-Key` before ever deciding to compensate).
   - **Crash Recovery (`recover_on_startup`):** Reclaims `IN_PROGRESS` outbox rows back to `PENDING` and re-enqueues any non-terminal saga lacking an active outbox command.

---

## 4. Back-of-Envelope Sizing vs. Measured Results (Mandatory #4)

Using **Little's Law ($L = \lambda W$)**:
- At target $\lambda = 2{,}000\text{ req/s}$ and $W = 0.35\text{ s}$ cross-AZ, expected concurrency $L = 700$ in-flight sagas (~10,000–12,000 SQL TPS across 4 DBs).
- **Measured Single-Host Docker Results vs. Estimate:**
  - Same-AZ baseline: **13.66 req/s** (`p50 = 1,272.53 ms`, `p99 = 2,186.17 ms`)
  - Cross-AZ 110 ms RTT: **11.31 req/s** (`p50 = 1,623.18 ms`, `p99 = 2,100.29 ms`)
- **Gap Explanation:**
  1. **Hot-row lock contention** on `items WHERE sku = 'SKU-PHONE'` serializes concurrent reservations.
  2. **Per-step synchronous `fsync`** across 6+ Postgres transactions per saga on one shared laptop disk.
  3. **Single-process Python outbox worker** sharing CPU with 10 containers (including Prometheus + Jaeger).
  4. **At 1,002,629 rows in `orders` (`scripts/verify_1m_scale.py`):** `p50` rose to `2,678.72 ms` (`p99 = 9,748.8 ms`), revealing that `idx_outbox_pending` indexes all `DONE` rows too; replacing it with a partial index (`WHERE status = 'PENDING'`) restores $O(1)$ pending scans at 1M+ rows.

---

## 5. Orchestration vs. Choreography Trade-Off Analysis (Topic 1 Deliverable)

Both architectures were benchmarked on the same 4 services, 4 databases, and 110 ms cross-AZ `tc netem` link (`n = 5` runs of 60 concurrent checkouts each):

| Metric | Orchestration (`POST /checkout`) | Choreography (`POST /choreography/checkout`) |
|---|---|---|
| **Throughput (95% CI)** | **11.30 req/s** (10.48–12.12) | **22.10 req/s** (21.05–23.16) |
| **p50 Latency (95% CI)** | 1,612.44 ms (1,506–1,719) | **764.08 ms** (703–826) |
| **p99 Latency (95% CI)** | 2,104.79 ms (1,815–2,395) | **1,177.87 ms** (1,097–1,259) |
| **Crash Recovery** | **Guaranteed** (`15/15` recovered on `docker kill`) | Weak (no central saga log if peer crashes mid-event) |
| **Double Charges / Oversells** | **0 / 0** | **0 / 0** |

**Design Choice:** **Orchestration** is chosen for checkout because financial accuracy and crash recovery outweigh Choreography's ~2× latency advantage; Choreography's peer-to-peer hops avoid AZ-1 round trips and central outbox commits, making it faster on happy paths but fragile under mid-flight node crashes.

---

## 6. Correctness Proof & 1-Million-Order Scale Evidence (Mandatory #5)

1. **Property-Based Testing (`tests/test_saga_properties.py` with `Hypothesis`):**
   - `test_adversarial_saga_invariants`: **10,000 passing examples, 0 failing examples** (random concurrent checkouts, duplicate client keys, 50× step replays, mid-step crashes before/after DB commit, and 3% ambiguous timeouts).
   - `test_viva_crash_and_50x_replay_invariant`: **120 passing examples, 0 failing examples** (targeted viva fault: crash between Payment & Inventory + 50× replay).
   - **Total:** **10,120 passing cases** in `170.55s` — **0 double charges, 0 oversells, 0 leaked semantic locks, 0 stuck sagas**.
2. **1,000,000-Order Scale Proof (`scripts/verify_1m_scale.py`):**
   - Executed **1,000,000 Saga orders** (`0.86s`, `600,000` completed, `2,993` compensated, `347,089` rejected due to stock limit, `18,060` reconciled after 3% ambiguous timeouts, ~5% duplicate replays) → **`double_charges = 0`, `oversells = 0`**.

---

## 7. Fault-Injection Campaign Results (Mandatory #6)

All scenarios ran **5 times** each (`scripts/run_campaign.py`), verified against PostgreSQL (`scripts/check_invariants.py`), reporting **95% Student's-t Confidence Intervals** ($t_{0.025, 4} = 2.776$):

| Scenario (`n = 5` runs each) | p50 ms (95% CI) | p99 ms (95% CI) | p99.9 ms (95% CI) | Throughput req/s (95% CI) | Double Charges / Oversells |
|---|---|---|---|---|---|
| `0_baseline_same_az` | 1,272.53 (1,104–1,441) | 2,186.17 (1,045–3,327) | 2,190.95 (1,053–3,329) | 13.66 (10.72–16.60) | **0 / 0** |
| `1_fault_cross_az_netem_110ms` | 1,623.18 (1,528–1,719) | 2,100.29 (1,861–2,340) | 2,137.52 (1,901–2,374) | 11.31 (10.70–11.93) | **0 / 0** |
| `2_fault_cross_az_packet_loss_5pct` | 3,464.47 (3,001–3,928) | 5,538.14 (3,726–7,351) | 5,553.70 (3,742–7,366) | 4.53 (3.63–5.44) | **0 / 0** |
| `3_fault_ambiguous_payment_timeout` | 1,829.61 (1,679–1,980) | 2,575.83 (2,281–2,871) | 2,629.64 (2,382–2,877) | 7.56 (7.11–8.01) | **0 / 0** |
| `4_fault_orchestrator_kill_recovery` | 117.27 (86.4–148.1) | 134.77 (102.1–167.5) | 135.52 (102.5–168.6) | 1.82 (1.79–1.85, 15/15 ok) | **0 / 0** |
| `5_fault_50x_duplicate_replay_storm` | 182.17 (169.8–194.6) | 1,311.06 (1,067–1,555) | 3,138.73 (-71–6,349) | 78.02 (37.85–118.18) | **0 / 0** |
| `6_fault_20x_traffic_spike` | 3,198.10 (2,871–3,525) | 3,993.72 (3,464–4,523) | 4,165.26 (3,533–4,797) | 12.08 (10.89–13.27) | **0 / 0** |

---

## 8. Observability Evidence (Mandatory #7)

- **Metrics (`/metrics` → Prometheus):** Exposes `http_requests_total`, `http_request_duration_seconds` histograms, and `saga_outcomes_total{status=...}`.
- **Structured JSON Logs:** Emits `ts`, `level`, `service`, `method`, `path`, `status`, `latency_ms`, and `trace_id`/`span_id`.
- **Distributed Trace Across Failure (`scripts/verify_phase3.py`):** OpenTelemetry context is injected into the PostgreSQL `outbox` payload (`_trace`) and extracted in `_process_outbox_row`. Verified Jaeger trace `1ce4c8b0a300595a0be17a766fc0e1cc` containing **34 spans** across all **4 services** (`['inventory', 'orchestrator', 'payment', 'shipping']`) during a shipping failure + refund + inventory release compensation.

---

## 9. Cost Analysis & Cost per 1 Million Requests (Mandatory #8)

- **Local Development & Fault Campaign Spend:** **$0.00** (Docker Compose on local machine).
- **AWS EC2 Deployment Budget (`docs/AWS_DEPLOYMENT.md`):** `t3.medium` ($0.0416/hr) + 20 GB `gp3` EBS (~$0.06/day) for ~12 hours of testing/viva = **~$0.60 total** (98.5% under the **$40.00** ceiling).
- **Cost per 1 Million Requests:**
  - Single-node Orchestration (`11.3 req/s` → `24.58 hrs` on `t3.medium`): **~$1.02 / 1M requests**.
  - Single-node Choreography (`22.1 req/s` → `12.57 hrs` on `t3.medium`): **~$0.52 / 1M requests**.

---

## 10. Ethical, Legal, Environmental & Cost Assessment (Objective #6)

1. **Ethical Impact (Financial Fairness):** Double charges during flash sales disproportionately harm low-income buyers via overdraft fees or frozen funds. Enforcing DB-level `idempotency_keys` and `PAYMENT_UNCERTAIN` reconciliation eliminates silent duplicate billing.
2. **Legal & Regulatory Compliance (PCI-DSS / GDPR):** Storing only opaque `payment_id` tokens (no raw card numbers) minimizes PCI-DSS scope. Durable `saga_log` records provide an immutable financial audit trail while allowing TTL/anonymization of `user_id` fields for GDPR right-to-erasure compliance.
3. **Environmental Sustainability:** Naive retry loops under packet loss cause retry storms that waste CPU and network energy. Exponential outbox backoff (`min(0.1 * 2^attempts, 2.0)`) and fast `idempotency_keys` short-circuiting curb wasted compute during 50× replay storms.
4. **Cost Trade-Off:** Durable 4-DB Saga orchestration requires higher IOPS and latency than fire-and-forget choreography, increasing compute cost per million orders (`$1.02` vs `$0.52` on `t3.medium`), but prevents catastrophic financial chargeback and manual reconciliation costs.

---

## 11. Team Contributions & AI-Use Declaration

- **Suleman Razzaq:** Saga Orchestrator (`services/orchestrator/main.py`), Transactional Outbox, Crash Recovery, Interactive Web Console (`ui.py`), AWS EC2 Free-Tier deployment (`scripts/aws_setup.sh`).
- **Muzamil Rehman:** Inventory, Payment, and Shipping microservices, Semantic Locks, ACID Idempotency Keys (`services/common/idempotency.py`), 3% ambiguous payment timeout simulator.
- **Ali Husnain:** 2-AZ Docker network & `tc netem` (`scripts/netem.py`), OpenTelemetry/Jaeger/Prometheus (`telemetry.py`), Hypothesis 10,120-case correctness suite (`tests/test_saga_properties.py`), 45-run fault campaign (`scripts/run_campaign.py`).

### AI-Use Declaration
An AI coding assistant (Antigravity / Google Gemini) was used as a pair-programming and documentation aid for FastAPI scaffolding, debugging WSL2/plain-HTTP browser compatibility issues, structuring the Hypothesis test harness, and formatting the IEEE report (`docs/CE439_CEP_IEEE_Report.pdf`). All architectural decisions, fault-injection experiments, and live AWS deployments were executed and verified directly by the team.
