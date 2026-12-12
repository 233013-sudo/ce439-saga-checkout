# CE-439 CEP: Exactly-Once Saga Checkout System (Python + Docker + AWS)

Solo implementation of **Topic 1: Exactly-once Saga orchestration across unreliable payment, inventory, and shipping services**.

## Architecture at a Glance
- **4 Microservices (FastAPI + Python 3.12 in Docker):**
  1. `orchestrator` — Order API, Durable Saga Log, Outbox Poller, Crash Recovery loop
  2. `inventory` — Stock management with Semantic Locks (`available_qty` vs `reserved_qty`) + Idempotency Keys
  3. `payment` — Payment processing with Idempotency Keys + simulated 3% ambiguous timeouts
  4. `shipping` — Shipment scheduling with Idempotency Keys
- **4 Isolated PostgreSQL Databases** (`orders_db`, `inventory_db`, `payments_db`, `shipping_db`)
- **2 Simulated Availability Zones** (`az-1`, `az-2`) using Docker networks + `tc netem` (80–150 ms cross-AZ RTT)
- **Observability:** Prometheus + Grafana + OpenTelemetry + Jaeger
- **Verification:** `Hypothesis` property-based tests (10,000+ cases) + automated fault-injection runner

## Build Order
1. **Phase 0 (Done/In Review):** [`docs/00-design-and-sizing.md`](docs/00-design-and-sizing.md) — Failure model, SLOs, error budget, Little's Law sizing.
2. **Phase 1:** Docker Compose + 4 FastAPI microservices + Postgres databases (happy-path checkout).
3. **Phase 2:** Custom Idempotency Keys, Semantic Locks, Durable Saga Log, Transactional Outbox & Crash Recovery.
4. **Phase 3:** 2-AZ network topology (`tc netem`), Prometheus metrics, and OpenTelemetry/Jaeger tracing.
5. **Phase 4:** `Hypothesis` property-based correctness suite (10,000+ cases).
6. **Phase 5:** Choreography mode comparison + 6-fault campaign (5 runs each, percentiles & 95% CI).
7. **Phase 6:** Deploy to AWS (EC2 / Docker Compose under $40 budget) + run final verification.
