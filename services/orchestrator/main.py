import asyncio
import json
import os
import uuid
from contextlib import asynccontextmanager, suppress
from typing import Any

import asyncpg
import httpx
from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse
from opentelemetry import trace
from pydantic import BaseModel, Field

from services.common.db import create_db_pool
from services.common.telemetry import (
    SAGA_OUTCOMES,
    extract_trace_context,
    inject_trace_context,
    setup_observability,
)
from services.orchestrator.ui import DASHBOARD_HTML

INVENTORY_URL = os.environ["INVENTORY_URL"]
PAYMENT_URL = os.environ["PAYMENT_URL"]
SHIPPING_URL = os.environ["SHIPPING_URL"]
ALLOW_DEBUG_FAULTS = os.environ.get("ALLOW_DEBUG_FAULTS", "false").lower() == "true"

TERMINAL_STATES = {"COMPLETED", "COMPENSATED", "FAILED"}

INIT_SQL = """
CREATE TABLE IF NOT EXISTS orders (
    saga_id TEXT PRIMARY KEY,
    idempotency_key TEXT UNIQUE NOT NULL,
    user_id TEXT NOT NULL,
    sku TEXT NOT NULL,
    qty INT NOT NULL,
    amount NUMERIC(10, 2) NOT NULL,
    status TEXT NOT NULL,
    payment_id TEXT,
    shipment_id TEXT,
    error_detail TEXT,
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS saga_log (
    id BIGSERIAL PRIMARY KEY,
    saga_id TEXT NOT NULL,
    step TEXT NOT NULL,
    status TEXT NOT NULL,
    detail JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS outbox (
    id BIGSERIAL PRIMARY KEY,
    saga_id TEXT NOT NULL,
    command TEXT NOT NULL,
    payload JSONB NOT NULL,
    status TEXT NOT NULL DEFAULT 'PENDING',
    attempts INT NOT NULL DEFAULT 0,
    next_attempt_at TIMESTAMPTZ DEFAULT now(),
    created_at TIMESTAMPTZ DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_outbox_pending ON outbox (status, next_attempt_at, id);
CREATE INDEX IF NOT EXISTS idx_saga_log_saga_id ON saga_log (saga_id, id);
"""


def _parse_json(val: Any) -> dict[str, Any]:
    if isinstance(val, str):
        return json.loads(val)
    return dict(val) if val else {}


async def _transition(
    conn: asyncpg.Connection,
    outbox_id: int | None,
    saga_id: str,
    order_status: str,
    log_step: str,
    log_detail: dict[str, Any] | None = None,
    next_command: str | None = None,
    next_payload: dict[str, Any] | None = None,
    payment_id: str | None = None,
    shipment_id: str | None = None,
    error_detail: str | None = None,
) -> None:
    """Atomically mark outbox done, update order status, append saga_log, and enqueue next outbox command."""
    async with conn.transaction():
        if outbox_id is not None:
            await conn.execute("UPDATE outbox SET status = 'DONE' WHERE id = $1", outbox_id)

        await conn.execute(
            """
            UPDATE orders
            SET status = $2,
                payment_id = COALESCE($3, payment_id),
                shipment_id = COALESCE($4, shipment_id),
                error_detail = COALESCE($5, error_detail),
                updated_at = now()
            WHERE saga_id = $1
            """,
            saga_id,
            order_status,
            payment_id,
            shipment_id,
            error_detail,
        )

        await conn.execute(
            """
            INSERT INTO saga_log (saga_id, step, status, detail)
            VALUES ($1, $2, $3, $4::jsonb)
            """,
            saga_id,
            log_step,
            order_status,
            json.dumps(log_detail or {}),
        )

        if next_command is not None:
            await conn.execute(
                """
                INSERT INTO outbox (saga_id, command, payload, status)
                VALUES ($1, $2, $3::jsonb, 'PENDING')
                """,
                saga_id,
                next_command,
                json.dumps(next_payload or {}),
            )


async def _reschedule_outbox(conn: asyncpg.Connection, outbox_id: int, delay_sec: float = 0.2) -> None:
    await conn.execute(
        """
        UPDATE outbox
        SET status = 'PENDING',
            next_attempt_at = now() + ($2 * interval '1 second')
        WHERE id = $1
        """,
        outbox_id,
        delay_sec,
    )


def _infer_recovery_command(status: str) -> str | None:
    return {
        "STARTED": "RESERVE_INVENTORY",
        "INVENTORY_HELD": "CHARGE_PAYMENT",
        "PAYMENT_UNCERTAIN": "RECONCILE_PAYMENT",
        "PAYMENT_CHARGED": "SCHEDULE_SHIPPING",
        "SHIPPING_SCHEDULED": "CONFIRM_INVENTORY",
        "COMPENSATING": "REFUND_PAYMENT",
    }.get(status)


async def recover_on_startup(pool: asyncpg.Pool) -> int:
    """Reclaim interrupted outbox tasks and resume any sagas left incomplete after a crash."""
    async with pool.acquire() as conn:
        await conn.execute(
            """
            UPDATE outbox
            SET status = 'PENDING', next_attempt_at = now()
            WHERE status = 'IN_PROGRESS'
            """
        )
        stuck_orders = await conn.fetch(
            """
            SELECT o.saga_id, o.user_id, o.sku, o.qty, o.amount::float AS amount,
                   o.status, o.payment_id, o.shipment_id
            FROM orders o
            WHERE o.status NOT IN ('COMPLETED', 'COMPENSATED', 'FAILED')
              AND NOT EXISTS (
                  SELECT 1 FROM outbox ob
                  WHERE ob.saga_id = o.saga_id AND ob.status IN ('PENDING', 'IN_PROGRESS')
              )
            """
        )
        recovered = 0
        for order in stuck_orders:
            cmd = _infer_recovery_command(order["status"])
            if not cmd:
                continue
            payload = {
                "user_id": order["user_id"],
                "sku": order["sku"],
                "qty": order["qty"],
                "amount": order["amount"],
                "payment_id": order["payment_id"],
                "shipment_id": order["shipment_id"],
            }
            async with conn.transaction():
                await conn.execute(
                    """
                    INSERT INTO outbox (saga_id, command, payload, status)
                    VALUES ($1, $2, $3::jsonb, 'PENDING')
                    """,
                    order["saga_id"],
                    cmd,
                    json.dumps(payload),
                )
                await conn.execute(
                    """
                    INSERT INTO saga_log (saga_id, step, status, detail)
                    VALUES ($1, 'CRASH_RECOVERY_RESUMED', $2, $3::jsonb)
                    """,
                    order["saga_id"],
                    order["status"],
                    json.dumps({"requeued_command": cmd}),
                )
            recovered += 1
        return recovered


def _notify_waiter(app: FastAPI, saga_id: str, order_dict: dict[str, Any]) -> None:
    if order_dict.get("status"):
        SAGA_OUTCOMES.labels(status=order_dict["status"]).inc()
    fut = app.state.waiters.get(saga_id)
    if fut and not fut.done():
        fut.set_result(order_dict)


async def _fetch_order_dict(conn: asyncpg.Connection, saga_id: str) -> dict[str, Any]:
    row = await conn.fetchrow(
        """
        SELECT saga_id, idempotency_key, user_id, sku, qty, amount::float AS amount,
               status, payment_id, shipment_id, error_detail
        FROM orders
        WHERE saga_id = $1
        """,
        saga_id,
    )
    return dict(row) if row else {}


async def _process_outbox_row(app: FastAPI, row: asyncpg.Record) -> None:
    outbox_id = row["id"]
    saga_id = row["saga_id"]
    command = row["command"]
    attempts = row["attempts"]
    payload = _parse_json(row["payload"])
    pool: asyncpg.Pool = app.state.pool
    tracer = trace.get_tracer("saga.orchestrator")
    parent_ctx = extract_trace_context(payload.get("_trace"))

    with tracer.start_as_current_span(f"outbox.{command}", context=parent_ctx) as span:
        span.set_attribute("saga.id", saga_id)
        span.set_attribute("saga.command", command)
        await _execute_outbox_command(app, outbox_id, saga_id, command, attempts, payload)


async def _execute_outbox_command(
    app: FastAPI,
    outbox_id: int,
    saga_id: str,
    command: str,
    attempts: int,
    payload: dict[str, Any],
) -> None:
    pool: asyncpg.Pool = app.state.pool
    client: httpx.AsyncClient = app.state.http
    async with pool.acquire() as conn:
        try:
            if command == "RESERVE_INVENTORY":
                resp = await client.post(
                    f"{INVENTORY_URL}/reserve",
                    headers={"Idempotency-Key": f"{saga_id}:reserve"},
                    json={"saga_id": saga_id, "sku": payload["sku"], "qty": payload["qty"]},
                )
                if resp.status_code == 200:
                    await _transition(
                        conn,
                        outbox_id,
                        saga_id,
                        "INVENTORY_HELD",
                        "INVENTORY_HELD",
                        resp.json(),
                        next_command="CHARGE_PAYMENT",
                        next_payload=payload,
                    )
                elif resp.status_code in (404, 409):
                    detail = resp.json().get("detail", "Inventory reservation failed")
                    await _transition(
                        conn,
                        outbox_id,
                        saga_id,
                        "FAILED",
                        "INVENTORY_FAILED",
                        {"detail": detail},
                        error_detail=detail,
                    )
                    _notify_waiter(app, saga_id, await _fetch_order_dict(conn, saga_id))
                else:
                    raise httpx.HTTPStatusError("Inventory error", request=resp.request, response=resp)

            elif command == "CHARGE_PAYMENT":
                headers = {"Idempotency-Key": f"{saga_id}:charge"}
                if ALLOW_DEBUG_FAULTS and payload.get("force_payment_fault"):
                    headers["X-Force-Payment-Fault"] = payload["force_payment_fault"]
                try:
                    resp = await client.post(
                        f"{PAYMENT_URL}/charge",
                        headers=headers,
                        json={
                            "saga_id": saga_id,
                            "user_id": payload["user_id"],
                            "amount": payload["amount"],
                        },
                    )
                    if resp.status_code == 200:
                        data = resp.json()
                        next_payload = {**payload, "payment_id": data["payment_id"]}
                        await _transition(
                            conn,
                            outbox_id,
                            saga_id,
                            "PAYMENT_CHARGED",
                            "PAYMENT_CHARGED",
                            data,
                            next_command="SCHEDULE_SHIPPING",
                            next_payload=next_payload,
                            payment_id=data["payment_id"],
                        )
                    elif resp.status_code in (400, 402):
                        detail = resp.json().get("detail", "Payment declined")
                        await _transition(
                            conn,
                            outbox_id,
                            saga_id,
                            "COMPENSATING",
                            "PAYMENT_DECLINED",
                            {"detail": detail},
                            next_command="RELEASE_INVENTORY",
                            next_payload=payload,
                            error_detail=detail,
                        )
                    else:
                        # 504 ambiguous gateway timeout -> reconcile before retrying or refunding
                        await _transition(
                            conn,
                            outbox_id,
                            saga_id,
                            "PAYMENT_UNCERTAIN",
                            "PAYMENT_TIMEOUT_AMBIGUOUS",
                            {"status_code": resp.status_code},
                            next_command="RECONCILE_PAYMENT",
                            next_payload={**payload, "reconcile_attempts": 0},
                        )
                except httpx.TimeoutException:
                    await _transition(
                        conn,
                        outbox_id,
                        saga_id,
                        "PAYMENT_UNCERTAIN",
                        "PAYMENT_TIMEOUT_AMBIGUOUS",
                        {"reason": "http_timeout"},
                        next_command="RECONCILE_PAYMENT",
                        next_payload={**payload, "reconcile_attempts": 0},
                    )

            elif command == "RECONCILE_PAYMENT":
                lookup = await client.get(f"{PAYMENT_URL}/payments/by-saga/{saga_id}")
                if lookup.status_code == 200 and lookup.json().get("status") == "CHARGED":
                    data = lookup.json()
                    next_payload = {**payload, "payment_id": data["payment_id"]}
                    await _transition(
                        conn,
                        outbox_id,
                        saga_id,
                        "PAYMENT_CHARGED",
                        "PAYMENT_RECONCILED_CHARGED",
                        data,
                        next_command="SCHEDULE_SHIPPING",
                        next_payload=next_payload,
                        payment_id=data["payment_id"],
                    )
                else:
                    reconcile_attempts = int(payload.get("reconcile_attempts", 0))
                    if reconcile_attempts < 2:
                        try:
                            retry_resp = await client.post(
                                f"{PAYMENT_URL}/charge",
                                headers={"Idempotency-Key": f"{saga_id}:charge"},
                                json={
                                    "saga_id": saga_id,
                                    "user_id": payload["user_id"],
                                    "amount": payload["amount"],
                                },
                            )
                            if retry_resp.status_code == 200:
                                data = retry_resp.json()
                                next_payload = {**payload, "payment_id": data["payment_id"]}
                                await _transition(
                                    conn,
                                    outbox_id,
                                    saga_id,
                                    "PAYMENT_CHARGED",
                                    "PAYMENT_RETRY_SUCCEEDED",
                                    data,
                                    next_command="SCHEDULE_SHIPPING",
                                    next_payload=next_payload,
                                    payment_id=data["payment_id"],
                                )
                            else:
                                await _transition(
                                    conn,
                                    outbox_id,
                                    saga_id,
                                    "PAYMENT_UNCERTAIN",
                                    "PAYMENT_RECONCILE_RETRY",
                                    {"attempt": reconcile_attempts + 1},
                                    next_command="RECONCILE_PAYMENT",
                                    next_payload={
                                        **payload,
                                        "reconcile_attempts": reconcile_attempts + 1,
                                    },
                                )
                        except httpx.TimeoutException:
                            await _transition(
                                conn,
                                outbox_id,
                                saga_id,
                                "PAYMENT_UNCERTAIN",
                                "PAYMENT_RECONCILE_RETRY",
                                {"attempt": reconcile_attempts + 1},
                                next_command="RECONCILE_PAYMENT",
                                next_payload={
                                    **payload,
                                    "reconcile_attempts": reconcile_attempts + 1,
                                },
                            )
                    else:
                        await _transition(
                            conn,
                            outbox_id,
                            saga_id,
                            "COMPENSATING",
                            "PAYMENT_RECONCILE_EXHAUSTED",
                            {"detail": "Payment gateway unreachable after retries"},
                            next_command="RELEASE_INVENTORY",
                            next_payload=payload,
                            error_detail="Payment gateway timeout",
                        )

            elif command == "SCHEDULE_SHIPPING":
                headers = {"Idempotency-Key": f"{saga_id}:schedule"}
                if ALLOW_DEBUG_FAULTS and payload.get("force_shipping_fault"):
                    headers["X-Force-Shipping-Fault"] = payload["force_shipping_fault"]

                resp = await client.post(
                    f"{SHIPPING_URL}/schedule",
                    headers=headers,
                    json={"saga_id": saga_id, "sku": payload["sku"], "qty": payload["qty"]},
                )
                if resp.status_code == 200:
                    data = resp.json()
                    next_payload = {**payload, "shipment_id": data["shipment_id"]}
                    await _transition(
                        conn,
                        outbox_id,
                        saga_id,
                        "SHIPPING_SCHEDULED",
                        "SHIPPING_SCHEDULED",
                        data,
                        next_command="CONFIRM_INVENTORY",
                        next_payload=next_payload,
                        shipment_id=data["shipment_id"],
                    )
                else:
                    detail = resp.json().get("detail", "Shipping failed")
                    await _transition(
                        conn,
                        outbox_id,
                        saga_id,
                        "COMPENSATING",
                        "SHIPPING_FAILED",
                        {"detail": detail},
                        next_command="REFUND_PAYMENT",
                        next_payload=payload,
                        error_detail=detail,
                    )

            elif command == "CONFIRM_INVENTORY":
                resp = await client.post(
                    f"{INVENTORY_URL}/confirm",
                    headers={"Idempotency-Key": f"{saga_id}:confirm"},
                    json={"saga_id": saga_id},
                )
                if resp.status_code == 200:
                    await _transition(
                        conn,
                        outbox_id,
                        saga_id,
                        "COMPLETED",
                        "SAGA_COMPLETED",
                        resp.json(),
                    )
                    _notify_waiter(app, saga_id, await _fetch_order_dict(conn, saga_id))
                else:
                    raise httpx.HTTPStatusError("Confirm error", request=resp.request, response=resp)

            elif command == "REFUND_PAYMENT":
                resp = await client.post(
                    f"{PAYMENT_URL}/refund",
                    headers={"Idempotency-Key": f"{saga_id}:refund"},
                    json={"saga_id": saga_id, "payment_id": payload.get("payment_id")},
                )
                if resp.status_code == 200:
                    await _transition(
                        conn,
                        outbox_id,
                        saga_id,
                        "COMPENSATING",
                        "PAYMENT_REFUNDED",
                        resp.json(),
                        next_command="RELEASE_INVENTORY",
                        next_payload=payload,
                    )
                else:
                    raise httpx.HTTPStatusError("Refund error", request=resp.request, response=resp)

            elif command == "RELEASE_INVENTORY":
                resp = await client.post(
                    f"{INVENTORY_URL}/release",
                    headers={"Idempotency-Key": f"{saga_id}:release"},
                    json={"saga_id": saga_id, "sku": payload["sku"], "qty": payload["qty"]},
                )
                if resp.status_code == 200:
                    await _transition(
                        conn,
                        outbox_id,
                        saga_id,
                        "COMPENSATED",
                        "SAGA_COMPENSATED",
                        resp.json(),
                    )
                    _notify_waiter(app, saga_id, await _fetch_order_dict(conn, saga_id))
                else:
                    raise httpx.HTTPStatusError("Release error", request=resp.request, response=resp)

            # Controlled crash injection hook for automated fault tests & viva demo
            if ALLOW_DEBUG_FAULTS and payload.get("crash_after_step") == command:
                os._exit(1)

            app.state.outbox_wakeup.set()

        except Exception as exc:
            if attempts >= 8:
                await _transition(
                    conn,
                    outbox_id,
                    saga_id,
                    "FAILED",
                    "OUTBOX_RETRIES_EXHAUSTED",
                    {"command": command, "error": str(exc)},
                    error_detail=str(exc),
                )
                _notify_waiter(app, saga_id, await _fetch_order_dict(conn, saga_id))
            else:
                await _reschedule_outbox(conn, outbox_id, delay_sec=min(0.1 * (2**attempts), 2.0))


async def _outbox_loop(app: FastAPI) -> None:
    pool: asyncpg.Pool = app.state.pool
    while not app.state.stop_event.is_set():
        async with pool.acquire() as conn:
            rows = await conn.fetch(
                """
                WITH next_rows AS (
                    SELECT id
                    FROM outbox
                    WHERE status = 'PENDING' AND next_attempt_at <= now()
                    ORDER BY id
                    FOR UPDATE SKIP LOCKED
                    LIMIT 20
                )
                UPDATE outbox o
                SET status = 'IN_PROGRESS', attempts = attempts + 1
                FROM next_rows
                WHERE o.id = next_rows.id
                RETURNING o.id, o.saga_id, o.command, o.payload, o.attempts
                """
            )

        if rows:
            await asyncio.gather(*(_process_outbox_row(app, row) for row in rows))
            continue

        app.state.outbox_wakeup.clear()
        with suppress(asyncio.TimeoutError):
            await asyncio.wait_for(app.state.outbox_wakeup.wait(), timeout=0.1)


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.pool = await create_db_pool()
    app.state.http = httpx.AsyncClient(timeout=3.0)
    app.state.waiters = {}
    app.state.outbox_wakeup = asyncio.Event()
    app.state.stop_event = asyncio.Event()

    async with app.state.pool.acquire() as conn:
        await conn.execute(INIT_SQL)

    app.state.recovered_on_boot = await recover_on_startup(app.state.pool)
    app.state.relay_task = asyncio.create_task(_outbox_loop(app))
    yield
    app.state.stop_event.set()
    app.state.outbox_wakeup.set()
    app.state.relay_task.cancel()
    with suppress(asyncio.CancelledError):
        await app.state.relay_task
    await app.state.http.aclose()
    await app.state.pool.close()


app = FastAPI(title="Order Saga Orchestrator", lifespan=lifespan)
logger = setup_observability(app, "orchestrator")


class CheckoutRequest(BaseModel):
    user_id: str
    sku: str = "SKU-PHONE"
    qty: int = Field(default=1, gt=0)
    amount: float = Field(default=499.99, gt=0)
    idempotency_key: str | None = None


@app.get("/", response_class=HTMLResponse)
async def dashboard_ui():
    return HTMLResponse(content=DASHBOARD_HTML)


@app.get("/api/stock/{sku}")
async def proxy_stock(sku: str):
    resp = await app.state.http.get(f"{INVENTORY_URL}/items/{sku}")
    if resp.status_code != 200:
        raise HTTPException(status_code=resp.status_code, detail="Inventory lookup failed")
    return resp.json()


@app.get("/api/dashboard")
async def dashboard_data():
    async with app.state.pool.acquire() as conn:
        counts = await conn.fetchrow(
            """
            SELECT
                COUNT(*) AS total,
                COUNT(*) FILTER (WHERE status = 'COMPLETED') AS completed,
                COUNT(*) FILTER (WHERE status = 'COMPENSATED') AS compensated,
                COUNT(*) FILTER (WHERE status = 'FAILED') AS failed,
                COUNT(*) FILTER (WHERE status NOT IN ('COMPLETED', 'COMPENSATED', 'FAILED')) AS in_flight
            FROM orders
            """
        )
        recent = await conn.fetch(
            """
            SELECT saga_id, sku, qty, status, payment_id, shipment_id
            FROM orders
            ORDER BY created_at DESC
            LIMIT 10
            """
        )
    return {
        "counts": dict(counts),
        "recent": [dict(r) for r in recent],
    }


@app.get("/health")
async def health():
    return {
        "status": "ok",
        "service": "orchestrator",
        "recovered_on_boot": getattr(app.state, "recovered_on_boot", 0),
    }


@app.get("/orders/{saga_id}")
async def get_order(saga_id: str):
    async with app.state.pool.acquire() as conn:
        order = await _fetch_order_dict(conn, saga_id)
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
    return order


@app.get("/sagas/{saga_id}/log")
async def get_saga_log(saga_id: str):
    rows = await app.state.pool.fetch(
        """
        SELECT id, saga_id, step, status, detail, created_at
        FROM saga_log
        WHERE saga_id = $1
        ORDER BY id
        """,
        saga_id,
    )
    if not rows:
        raise HTTPException(status_code=404, detail="Saga not found")
    return [
        {
            "id": r["id"],
            "saga_id": r["saga_id"],
            "step": r["step"],
            "status": r["status"],
            "detail": _parse_json(r["detail"]),
            "created_at": r["created_at"].isoformat(),
        }
        for r in rows
    ]


@app.post("/checkout")
async def checkout(
    req: CheckoutRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    x_force_payment_fault: str | None = Header(default=None, alias="X-Force-Payment-Fault"),
    x_force_shipping_fault: str | None = Header(default=None, alias="X-Force-Shipping-Fault"),
    x_crash_after_step: str | None = Header(default=None, alias="X-Crash-After-Step"),
):
    idem_key = idempotency_key or req.idempotency_key or f"auto-{uuid.uuid4().hex}"
    pool: asyncpg.Pool = app.state.pool

    async with pool.acquire() as conn:
        async with conn.transaction():
            await conn.execute("SELECT pg_advisory_xact_lock(hashtext($1))", idem_key)
            existing = await conn.fetchrow(
                """
                SELECT saga_id, idempotency_key, user_id, sku, qty, amount::float AS amount,
                       status, payment_id, shipment_id, error_detail
                FROM orders
                WHERE idempotency_key = $1
                """,
                idem_key,
            )
            if existing:
                order = dict(existing)
                saga_id = order["saga_id"]
                replayed = True
            else:
                saga_id = f"saga-{uuid.uuid4().hex[:12]}"
                initial_payload: dict[str, Any] = {
                    "user_id": req.user_id,
                    "sku": req.sku,
                    "qty": req.qty,
                    "amount": req.amount,
                    "_trace": inject_trace_context(),
                }
                if ALLOW_DEBUG_FAULTS:
                    if x_force_payment_fault:
                        initial_payload["force_payment_fault"] = x_force_payment_fault
                    if x_force_shipping_fault:
                        initial_payload["force_shipping_fault"] = x_force_shipping_fault
                    if x_crash_after_step:
                        initial_payload["crash_after_step"] = x_crash_after_step

                await conn.execute(
                    """
                    INSERT INTO orders (saga_id, idempotency_key, user_id, sku, qty, amount, status)
                    VALUES ($1, $2, $3, $4, $5, $6, 'STARTED')
                    """,
                    saga_id,
                    idem_key,
                    req.user_id,
                    req.sku,
                    req.qty,
                    req.amount,
                )
                await conn.execute(
                    """
                    INSERT INTO saga_log (saga_id, step, status, detail)
                    VALUES ($1, 'SAGA_STARTED', 'STARTED', $2::jsonb)
                    """,
                    saga_id,
                    json.dumps({"idempotency_key": idem_key, "sku": req.sku, "qty": req.qty}),
                )
                await conn.execute(
                    """
                    INSERT INTO outbox (saga_id, command, payload, status)
                    VALUES ($1, 'RESERVE_INVENTORY', $2::jsonb, 'PENDING')
                    """,
                    saga_id,
                    json.dumps(initial_payload),
                )
                order = {"saga_id": saga_id, "status": "STARTED"}
                replayed = False

    if order["status"] not in TERMINAL_STATES:
        fut = app.state.waiters.get(saga_id)
        if fut is None or fut.done():
            fut = asyncio.get_running_loop().create_future()
            app.state.waiters[saga_id] = fut

        app.state.outbox_wakeup.set()
        try:
            order = await asyncio.wait_for(asyncio.shield(fut), timeout=10.0)
        except asyncio.TimeoutError:
            async with pool.acquire() as conn:
                order = await _fetch_order_dict(conn, saga_id)
        finally:
            if app.state.waiters.get(saga_id) is fut and fut.done():
                app.state.waiters.pop(saga_id, None)

    result = {**order, "idempotent_replay": replayed}
    if order["status"] == "COMPLETED":
        return result
    if order["status"] in ("COMPENSATED", "FAILED"):
        status_code = 409 if order["status"] == "FAILED" else 502
        return JSONResponse(status_code=status_code, content=result)
    return JSONResponse(status_code=202, content=result)


class OrderResultEvent(BaseModel):
    saga_id: str
    status: str
    payment_id: str | None = None
    shipment_id: str | None = None
    error_detail: str | None = None


@app.post("/events/order-result")
async def on_order_result(evt: OrderResultEvent):
    """Choreography completion callback from peer services."""
    async with app.state.pool.acquire() as conn:
        await conn.execute(
            """
            UPDATE orders
            SET status = $2,
                payment_id = COALESCE($3, payment_id),
                shipment_id = COALESCE($4, shipment_id),
                error_detail = COALESCE($5, error_detail),
                updated_at = now()
            WHERE saga_id = $1
            """,
            evt.saga_id,
            evt.status,
            evt.payment_id,
            evt.shipment_id,
            evt.error_detail,
        )
        order = await _fetch_order_dict(conn, evt.saga_id)
    if order:
        _notify_waiter(app, evt.saga_id, order)
    return {"ok": True}


@app.post("/choreography/checkout")
async def choreography_checkout(
    req: CheckoutRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
):
    """Event-driven Choreography mode across the same 4 services for Topic 1 comparison."""
    idem_key = idempotency_key or req.idempotency_key or f"choreo-{uuid.uuid4().hex}"
    pool: asyncpg.Pool = app.state.pool

    async with pool.acquire() as conn:
        async with conn.transaction():
            await conn.execute("SELECT pg_advisory_xact_lock(hashtext($1))", idem_key)
            existing = await conn.fetchrow(
                """
                SELECT saga_id, idempotency_key, user_id, sku, qty, amount::float AS amount,
                       status, payment_id, shipment_id, error_detail
                FROM orders WHERE idempotency_key = $1
                """,
                idem_key,
            )
            if existing:
                order = dict(existing)
                saga_id = order["saga_id"]
                replayed = True
            else:
                saga_id = f"choreo-{uuid.uuid4().hex[:12]}"
                await conn.execute(
                    """
                    INSERT INTO orders (saga_id, idempotency_key, user_id, sku, qty, amount, status)
                    VALUES ($1, $2, $3, $4, $5, $6, 'CHOREO_STARTED')
                    """,
                    saga_id,
                    idem_key,
                    req.user_id,
                    req.sku,
                    req.qty,
                    req.amount,
                )
                order = {"saga_id": saga_id, "status": "CHOREO_STARTED"}
                replayed = False

    if order["status"] not in TERMINAL_STATES:
        fut = app.state.waiters.get(saga_id)
        if fut is None or fut.done():
            fut = asyncio.get_running_loop().create_future()
            app.state.waiters[saga_id] = fut

        if not replayed:
            asyncio.create_task(
                app.state.http.post(
                    f"{INVENTORY_URL}/events/order-created",
                    json={
                        "saga_id": saga_id,
                        "user_id": req.user_id,
                        "sku": req.sku,
                        "qty": req.qty,
                        "amount": req.amount,
                    },
                )
            )
        try:
            order = await asyncio.wait_for(asyncio.shield(fut), timeout=10.0)
        except asyncio.TimeoutError:
            async with pool.acquire() as conn:
                order = await _fetch_order_dict(conn, saga_id)
        finally:
            if app.state.waiters.get(saga_id) is fut and fut.done():
                app.state.waiters.pop(saga_id, None)

    result = {**order, "idempotent_replay": replayed, "mode": "choreography"}
    if order["status"] == "COMPLETED":
        return result
    if order["status"] in ("COMPENSATED", "FAILED"):
        status_code = 409 if order["status"] == "FAILED" else 502
        return JSONResponse(status_code=status_code, content=result)
    return JSONResponse(status_code=202, content=result)
