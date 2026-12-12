import os
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from services.common.db import create_db_pool
from services.common.idempotency import run_idempotent
from services.common.telemetry import setup_observability

PAYMENT_URL = os.environ.get("PAYMENT_URL", "")
ORCHESTRATOR_URL = os.environ.get("ORCHESTRATOR_URL", "")

INIT_SQL = """
CREATE TABLE IF NOT EXISTS items (
    sku TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    available_qty INT NOT NULL CHECK (available_qty >= 0),
    reserved_qty INT NOT NULL DEFAULT 0 CHECK (reserved_qty >= 0)
);

ALTER TABLE items ADD COLUMN IF NOT EXISTS reserved_qty INT NOT NULL DEFAULT 0;

CREATE TABLE IF NOT EXISTS reservations (
    saga_id TEXT PRIMARY KEY,
    sku TEXT NOT NULL,
    qty INT NOT NULL CHECK (qty > 0),
    status TEXT NOT NULL CHECK (status IN ('HELD', 'CONFIRMED', 'RELEASED')),
    updated_at TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS idempotency_keys (
    key TEXT PRIMARY KEY,
    status_code INT NOT NULL,
    response_body JSONB NOT NULL,
    created_at TIMESTAMPTZ DEFAULT now()
);

INSERT INTO items (sku, name, available_qty, reserved_qty)
VALUES
    ('SKU-PHONE', 'Flash-Sale Smartphone', 1000, 0),
    ('SKU-LAPTOP', 'Developer Laptop', 500, 0),
    ('SKU-HEADPHONES', 'Wireless Headphones', 2000, 0)
ON CONFLICT (sku) DO NOTHING;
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


app = FastAPI(title="Inventory Service", lifespan=lifespan)
logger = setup_observability(app, "inventory")


class StockRequest(BaseModel):
    saga_id: str
    sku: str
    qty: int = Field(gt=0)


class SagaRef(BaseModel):
    saga_id: str


@app.get("/health")
async def health():
    return {"status": "ok", "service": "inventory"}


@app.get("/items/{sku}")
async def get_item(sku: str):
    row = await app.state.pool.fetchrow(
        "SELECT sku, name, available_qty, reserved_qty FROM items WHERE sku = $1",
        sku,
    )
    if not row:
        raise HTTPException(status_code=404, detail="SKU not found")
    return dict(row)


@app.get("/reservations/{saga_id}")
async def get_reservation(saga_id: str):
    row = await app.state.pool.fetchrow(
        "SELECT saga_id, sku, qty, status FROM reservations WHERE saga_id = $1",
        saga_id,
    )
    if not row:
        raise HTTPException(status_code=404, detail="Reservation not found")
    return dict(row)


@app.post("/reserve")
async def reserve_stock(
    req: StockRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
):
    key = idempotency_key or f"{req.saga_id}:reserve"

    async def _do(conn):
        existing = await conn.fetchrow(
            "SELECT status FROM reservations WHERE saga_id = $1", req.saga_id
        )
        if existing:
            return 200, {"saga_id": req.saga_id, "sku": req.sku, "status": existing["status"]}

        # Semantic lock: move stock from available_qty into reserved_qty so dirty reads cannot oversell
        row = await conn.fetchrow(
            """
            UPDATE items
            SET available_qty = available_qty - $2,
                reserved_qty = reserved_qty + $2
            WHERE sku = $1 AND available_qty >= $2
            RETURNING sku, available_qty, reserved_qty
            """,
            req.sku,
            req.qty,
        )
        if not row:
            return 409, {"detail": "Insufficient stock or unknown SKU"}

        await conn.execute(
            """
            INSERT INTO reservations (saga_id, sku, qty, status)
            VALUES ($1, $2, $3, 'HELD')
            """,
            req.saga_id,
            req.sku,
            req.qty,
        )
        return 200, {
            "saga_id": req.saga_id,
            "sku": row["sku"],
            "available_qty": row["available_qty"],
            "reserved_qty": row["reserved_qty"],
            "status": "HELD",
        }

    async with app.state.pool.acquire() as conn:
        status_code, body, replayed = await run_idempotent(conn, key, _do)

    if status_code >= 400:
        raise HTTPException(status_code=status_code, detail=body.get("detail", "Reserve failed"))
    return {**body, "idempotent_replay": replayed}


@app.post("/confirm")
async def confirm_stock(
    req: SagaRef,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
):
    key = idempotency_key or f"{req.saga_id}:confirm"

    async def _do(conn):
        res = await conn.fetchrow(
            "SELECT sku, qty, status FROM reservations WHERE saga_id = $1 FOR UPDATE",
            req.saga_id,
        )
        if not res:
            return 404, {"detail": "Reservation not found"}
        if res["status"] == "CONFIRMED":
            return 200, {"saga_id": req.saga_id, "status": "CONFIRMED"}
        if res["status"] != "HELD":
            return 409, {"detail": f"Cannot confirm reservation in state {res['status']}"}

        await conn.execute(
            "UPDATE items SET reserved_qty = reserved_qty - $2 WHERE sku = $1",
            res["sku"],
            res["qty"],
        )
        await conn.execute(
            "UPDATE reservations SET status = 'CONFIRMED', updated_at = now() WHERE saga_id = $1",
            req.saga_id,
        )
        return 200, {"saga_id": req.saga_id, "sku": res["sku"], "status": "CONFIRMED"}

    async with app.state.pool.acquire() as conn:
        status_code, body, replayed = await run_idempotent(conn, key, _do)

    if status_code >= 400:
        raise HTTPException(status_code=status_code, detail=body.get("detail", "Confirm failed"))
    return {**body, "idempotent_replay": replayed}


@app.post("/release")
async def release_stock(
    req: StockRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
):
    key = idempotency_key or f"{req.saga_id}:release"

    async def _do(conn):
        res = await conn.fetchrow(
            "SELECT sku, qty, status FROM reservations WHERE saga_id = $1 FOR UPDATE",
            req.saga_id,
        )
        if not res:
            return 200, {"saga_id": req.saga_id, "status": "NOOP_NOT_HELD"}
        if res["status"] != "HELD":
            return 200, {"saga_id": req.saga_id, "status": res["status"]}

        await conn.execute(
            """
            UPDATE items
            SET available_qty = available_qty + $2,
                reserved_qty = reserved_qty - $2
            WHERE sku = $1
            """,
            res["sku"],
            res["qty"],
        )
        await conn.execute(
            "UPDATE reservations SET status = 'RELEASED', updated_at = now() WHERE saga_id = $1",
            req.saga_id,
        )
        return 200, {"saga_id": req.saga_id, "sku": res["sku"], "status": "RELEASED"}

    async with app.state.pool.acquire() as conn:
        status_code, body, replayed = await run_idempotent(conn, key, _do)

    return {**body, "idempotent_replay": replayed}


class RestockRequest(BaseModel):
    sku: str
    qty: int = Field(gt=0)


class OrderCreatedEvent(BaseModel):
    saga_id: str
    user_id: str
    sku: str
    qty: int = Field(gt=0)
    amount: float = Field(gt=0)


@app.post("/admin/restock")
async def restock(req: RestockRequest):
    row = await app.state.pool.fetchrow(
        "UPDATE items SET available_qty = available_qty + $2 WHERE sku = $1 RETURNING sku, available_qty, reserved_qty",
        req.sku,
        req.qty,
    )
    if not row:
        raise HTTPException(status_code=404, detail="SKU not found")
    return dict(row)


@app.post("/events/order-created")
async def on_order_created(evt: OrderCreatedEvent):
    """Choreography handler: reserve stock then emit InventoryReserved to Payment."""
    try:
        await reserve_stock(StockRequest(saga_id=evt.saga_id, sku=evt.sku, qty=evt.qty), idempotency_key=f"{evt.saga_id}:reserve")
    except HTTPException as exc:
        await app.state.http.post(
            f"{ORCHESTRATOR_URL}/events/order-result",
            json={"saga_id": evt.saga_id, "status": "FAILED", "error_detail": exc.detail},
        )
        return {"status": "FAILED"}

    await app.state.http.post(
        f"{PAYMENT_URL}/events/inventory-reserved",
        json=evt.model_dump(),
    )
    return {"status": "DISPATCHED"}
