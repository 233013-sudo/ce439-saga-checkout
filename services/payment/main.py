import asyncio
import os
import random
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from services.common.db import create_db_pool
from services.common.idempotency import run_idempotent
from services.common.telemetry import setup_observability

PAYMENT_TIMEOUT_RATE = float(os.environ.get("PAYMENT_TIMEOUT_RATE", "0.03"))
SHIPPING_URL = os.environ.get("SHIPPING_URL", "")
INVENTORY_URL = os.environ.get("INVENTORY_URL", "")
ORCHESTRATOR_URL = os.environ.get("ORCHESTRATOR_URL", "")

import httpx

INIT_SQL = """
CREATE TABLE IF NOT EXISTS payments (
    payment_id TEXT PRIMARY KEY,
    saga_id TEXT UNIQUE NOT NULL,
    user_id TEXT NOT NULL,
    amount NUMERIC(10, 2) NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('CHARGED', 'REFUNDED')),
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS idempotency_keys (
    key TEXT PRIMARY KEY,
    status_code INT NOT NULL,
    response_body JSONB NOT NULL,
    created_at TIMESTAMPTZ DEFAULT now()
);
"""


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.pool = await create_db_pool()
    app.state.http = httpx.AsyncClient(timeout=3.0)
    async with app.state.pool.acquire() as conn:
        await conn.execute(INIT_SQL)
    yield
    await app.state.http.aclose()
    await app.state.pool.close()


app = FastAPI(title="Payment Service", lifespan=lifespan)
logger = setup_observability(app, "payment")


class ChargeRequest(BaseModel):
    saga_id: str
    user_id: str
    amount: float = Field(gt=0)


class RefundRequest(BaseModel):
    saga_id: str
    payment_id: str | None = None


@app.get("/health")
async def health():
    return {"status": "ok", "service": "payment", "timeout_rate": PAYMENT_TIMEOUT_RATE}


@app.get("/payments/by-saga/{saga_id}")
async def get_payment_by_saga(saga_id: str):
    row = await app.state.pool.fetchrow(
        "SELECT payment_id, saga_id, user_id, amount::float AS amount, status FROM payments WHERE saga_id = $1",
        saga_id,
    )
    if not row:
        raise HTTPException(status_code=404, detail="Payment not found")
    return dict(row)


def _pick_fault(forced_fault: str | None) -> str | None:
    if forced_fault in {"timeout_after_charge", "timeout_before_charge", "fail"}:
        return forced_fault
    if PAYMENT_TIMEOUT_RATE > 0 and random.random() < PAYMENT_TIMEOUT_RATE:
        return random.choice(["timeout_after_charge", "timeout_before_charge"])
    return None


@app.post("/charge")
async def charge(
    req: ChargeRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    x_force_payment_fault: str | None = Header(default=None, alias="X-Force-Payment-Fault"),
):
    key = idempotency_key or f"{req.saga_id}:charge"
    fault = _pick_fault(x_force_payment_fault)

    if fault == "timeout_before_charge":
        await asyncio.sleep(0.25)
        raise HTTPException(status_code=504, detail="Payment gateway timeout before charge")

    async def _do(conn):
        if fault == "fail":
            return 402, {"detail": "Payment declined"}

        existing = await conn.fetchrow(
            "SELECT payment_id, status FROM payments WHERE saga_id = $1",
            req.saga_id,
        )
        if existing:
            return 200, {
                "payment_id": existing["payment_id"],
                "saga_id": req.saga_id,
                "status": existing["status"],
            }

        payment_id = f"pay-{uuid.uuid4().hex[:12]}"
        await conn.execute(
            """
            INSERT INTO payments (payment_id, saga_id, user_id, amount, status)
            VALUES ($1, $2, $3, $4, 'CHARGED')
            """,
            payment_id,
            req.saga_id,
            req.user_id,
            req.amount,
        )
        return 200, {"payment_id": payment_id, "saga_id": req.saga_id, "status": "CHARGED"}

    async with app.state.pool.acquire() as conn:
        status_code, body, replayed = await run_idempotent(conn, key, _do)

    # Ambiguous gateway fault: DB charge committed, but HTTP response times out!
    if fault == "timeout_after_charge" and not replayed and status_code == 200:
        await asyncio.sleep(0.25)
        raise HTTPException(
            status_code=504,
            detail="Payment gateway timeout (ambiguous: charge may have succeeded)",
        )

    if status_code >= 400:
        raise HTTPException(status_code=status_code, detail=body.get("detail", "Payment failed"))
    return {**body, "idempotent_replay": replayed}


@app.post("/refund")
async def refund(
    req: RefundRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
):
    key = idempotency_key or f"{req.saga_id}:refund"

    async def _do(conn):
        row = await conn.fetchrow(
            "SELECT payment_id, status FROM payments WHERE saga_id = $1 FOR UPDATE",
            req.saga_id,
        )
        if not row:
            return 200, {"saga_id": req.saga_id, "status": "NO_CHARGE_TO_REFUND"}
        if row["status"] == "REFUNDED":
            return 200, {
                "payment_id": row["payment_id"],
                "saga_id": req.saga_id,
                "status": "REFUNDED",
            }

        await conn.execute(
            "UPDATE payments SET status = 'REFUNDED', updated_at = now() WHERE saga_id = $1",
            req.saga_id,
        )
        return 200, {
            "payment_id": row["payment_id"],
            "saga_id": req.saga_id,
            "status": "REFUNDED",
        }

    async with app.state.pool.acquire() as conn:
        status_code, body, replayed = await run_idempotent(conn, key, _do)

    return {**body, "idempotent_replay": replayed}


class InventoryReservedEvent(BaseModel):
    saga_id: str
    user_id: str
    sku: str
    qty: int = Field(gt=0)
    amount: float = Field(gt=0)


@app.post("/events/inventory-reserved")
async def on_inventory_reserved(evt: InventoryReservedEvent):
    """Choreography handler: charge locally (reconciling 3% timeout), then emit to Shipping or compensate Inventory."""
    payment_id = None
    for attempt in range(3):
        try:
            res = await charge(
                ChargeRequest(saga_id=evt.saga_id, user_id=evt.user_id, amount=evt.amount),
                idempotency_key=f"{evt.saga_id}:charge",
                x_force_payment_fault=None,
            )
            payment_id = res["payment_id"]
            break
        except HTTPException as exc:
            if exc.status_code == 504:
                row = await app.state.pool.fetchrow(
                    "SELECT payment_id, status FROM payments WHERE saga_id = $1", evt.saga_id
                )
                if row and row["status"] == "CHARGED":
                    payment_id = row["payment_id"]
                    break
                continue
            payment_id = None
            break

    if not payment_id:
        await app.state.http.post(
            f"{INVENTORY_URL}/release",
            headers={"Idempotency-Key": f"{evt.saga_id}:release"},
            json={"saga_id": evt.saga_id, "sku": evt.sku, "qty": evt.qty},
        )
        await app.state.http.post(
            f"{ORCHESTRATOR_URL}/events/order-result",
            json={"saga_id": evt.saga_id, "status": "COMPENSATED", "error_detail": "Choreography payment failed"},
        )
        return {"status": "COMPENSATED"}

    await app.state.http.post(
        f"{SHIPPING_URL}/events/payment-charged",
        json={**evt.model_dump(), "payment_id": payment_id},
    )
    return {"status": "DISPATCHED"}
