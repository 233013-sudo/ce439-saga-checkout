import os
import uuid
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from services.common.db import create_db_pool

INVENTORY_URL = os.environ["INVENTORY_URL"]
PAYMENT_URL = os.environ["PAYMENT_URL"]
SHIPPING_URL = os.environ["SHIPPING_URL"]

INIT_SQL = """
CREATE TABLE IF NOT EXISTS orders (
    saga_id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    sku TEXT NOT NULL,
    qty INT NOT NULL,
    amount NUMERIC(10, 2) NOT NULL,
    status TEXT NOT NULL,
    payment_id TEXT,
    shipment_id TEXT,
    created_at TIMESTAMPTZ DEFAULT now()
);
"""


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.pool = await create_db_pool()
    app.state.http = httpx.AsyncClient(timeout=5.0)
    async with app.state.pool.acquire() as conn:
        await conn.execute(INIT_SQL)
    yield
    await app.state.http.aclose()
    await app.state.pool.close()


app = FastAPI(title="Order Saga Orchestrator", lifespan=lifespan)


class CheckoutRequest(BaseModel):
    user_id: str
    sku: str = "SKU-PHONE"
    qty: int = Field(default=1, gt=0)
    amount: float = Field(default=499.99, gt=0)


@app.get("/health")
async def health():
    return {"status": "ok", "service": "orchestrator"}


@app.get("/orders/{saga_id}")
async def get_order(saga_id: str):
    row = await app.state.pool.fetchrow("SELECT * FROM orders WHERE saga_id = $1", saga_id)
    if not row:
        raise HTTPException(status_code=404, detail="Order not found")
    return dict(row)


async def _compensate_inventory(client: httpx.AsyncClient, saga_id: str, sku: str, qty: int):
    await client.post(
        f"{INVENTORY_URL}/release",
        json={"saga_id": saga_id, "sku": sku, "qty": qty},
    )


async def _compensate_payment(client: httpx.AsyncClient, saga_id: str, payment_id: str):
    await client.post(
        f"{PAYMENT_URL}/refund",
        json={"saga_id": saga_id, "payment_id": payment_id},
    )


@app.post("/checkout")
async def checkout(req: CheckoutRequest):
    saga_id = f"saga-{uuid.uuid4().hex[:12]}"
    pool = app.state.pool
    client: httpx.AsyncClient = app.state.http

    await pool.execute(
        """
        INSERT INTO orders (saga_id, user_id, sku, qty, amount, status)
        VALUES ($1, $2, $3, $4, $5, 'STARTED')
        """,
        saga_id,
        req.user_id,
        req.sku,
        req.qty,
        req.amount,
    )

    # Step 1: Reserve inventory
    inv_resp = await client.post(
        f"{INVENTORY_URL}/reserve",
        json={"saga_id": saga_id, "sku": req.sku, "qty": req.qty},
    )
    if inv_resp.status_code != 200:
        await pool.execute("UPDATE orders SET status = 'FAILED' WHERE saga_id = $1", saga_id)
        raise HTTPException(status_code=409, detail="Inventory reservation failed")

    # Step 2: Charge payment (compensate inventory if payment fails)
    pay_resp = await client.post(
        f"{PAYMENT_URL}/charge",
        json={"saga_id": saga_id, "user_id": req.user_id, "amount": req.amount},
    )
    if pay_resp.status_code != 200:
        await _compensate_inventory(client, saga_id, req.sku, req.qty)
        await pool.execute("UPDATE orders SET status = 'COMPENSATED' WHERE saga_id = $1", saga_id)
        raise HTTPException(status_code=502, detail="Payment failed; inventory released")
    payment_id = pay_resp.json()["payment_id"]

    # Step 3: Schedule shipping (compensate payment + inventory if shipping fails)
    ship_resp = await client.post(
        f"{SHIPPING_URL}/schedule",
        json={"saga_id": saga_id, "sku": req.sku, "qty": req.qty},
    )
    if ship_resp.status_code != 200:
        await _compensate_payment(client, saga_id, payment_id)
        await _compensate_inventory(client, saga_id, req.sku, req.qty)
        await pool.execute("UPDATE orders SET status = 'COMPENSATED' WHERE saga_id = $1", saga_id)
        raise HTTPException(status_code=502, detail="Shipping failed; order compensated")
    shipment_id = ship_resp.json()["shipment_id"]

    await pool.execute(
        """
        UPDATE orders
        SET status = 'COMPLETED', payment_id = $2, shipment_id = $3
        WHERE saga_id = $1
        """,
        saga_id,
        payment_id,
        shipment_id,
    )

    return {
        "saga_id": saga_id,
        "status": "COMPLETED",
        "payment_id": payment_id,
        "shipment_id": shipment_id,
    }
