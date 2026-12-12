import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from services.common.db import create_db_pool
from services.common.idempotency import run_idempotent
from services.common.telemetry import setup_observability

INIT_SQL = """
CREATE TABLE IF NOT EXISTS shipments (
    shipment_id TEXT PRIMARY KEY,
    saga_id TEXT UNIQUE NOT NULL,
    sku TEXT NOT NULL,
    qty INT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('SCHEDULED', 'CANCELLED')),
    created_at TIMESTAMPTZ DEFAULT now()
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
    async with app.state.pool.acquire() as conn:
        await conn.execute(INIT_SQL)
    yield
    await app.state.pool.close()


app = FastAPI(title="Shipping Service", lifespan=lifespan)
logger = setup_observability(app, "shipping")


class ScheduleRequest(BaseModel):
    saga_id: str
    sku: str
    qty: int = Field(gt=0)


class SagaRef(BaseModel):
    saga_id: str


@app.get("/health")
async def health():
    return {"status": "ok", "service": "shipping"}


@app.get("/shipments/by-saga/{saga_id}")
async def get_shipment_by_saga(saga_id: str):
    row = await app.state.pool.fetchrow(
        "SELECT shipment_id, saga_id, sku, qty, status FROM shipments WHERE saga_id = $1",
        saga_id,
    )
    if not row:
        raise HTTPException(status_code=404, detail="Shipment not found")
    return dict(row)


@app.post("/schedule")
async def schedule_shipment(
    req: ScheduleRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    x_force_shipping_fault: str | None = Header(default=None, alias="X-Force-Shipping-Fault"),
):
    key = idempotency_key or f"{req.saga_id}:schedule"

    async def _do(conn):
        if x_force_shipping_fault == "fail":
            return 503, {"detail": "Shipping carrier unavailable"}

        existing = await conn.fetchrow(
            "SELECT shipment_id, status FROM shipments WHERE saga_id = $1",
            req.saga_id,
        )
        if existing:
            return 200, {
                "shipment_id": existing["shipment_id"],
                "saga_id": req.saga_id,
                "status": existing["status"],
            }

        shipment_id = f"ship-{uuid.uuid4().hex[:12]}"
        await conn.execute(
            """
            INSERT INTO shipments (shipment_id, saga_id, sku, qty, status)
            VALUES ($1, $2, $3, $4, 'SCHEDULED')
            """,
            shipment_id,
            req.saga_id,
            req.sku,
            req.qty,
        )
        return 200, {
            "shipment_id": shipment_id,
            "saga_id": req.saga_id,
            "status": "SCHEDULED",
        }

    async with app.state.pool.acquire() as conn:
        status_code, body, replayed = await run_idempotent(conn, key, _do)

    if status_code >= 400:
        raise HTTPException(status_code=status_code, detail=body.get("detail", "Shipping failed"))
    return {**body, "idempotent_replay": replayed}


@app.post("/cancel")
async def cancel_shipment(
    req: SagaRef,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
):
    key = idempotency_key or f"{req.saga_id}:cancel"

    async def _do(conn):
        row = await conn.fetchrow(
            "SELECT shipment_id FROM shipments WHERE saga_id = $1 FOR UPDATE",
            req.saga_id,
        )
        if not row:
            return 200, {"saga_id": req.saga_id, "status": "NO_SHIPMENT_TO_CANCEL"}

        await conn.execute(
            "UPDATE shipments SET status = 'CANCELLED' WHERE saga_id = $1",
            req.saga_id,
        )
        return 200, {
            "shipment_id": row["shipment_id"],
            "saga_id": req.saga_id,
            "status": "CANCELLED",
        }

    async with app.state.pool.acquire() as conn:
        status_code, body, replayed = await run_idempotent(conn, key, _do)

    return {**body, "idempotent_replay": replayed}
