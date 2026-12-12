from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from services.common.db import create_db_pool

INIT_SQL = """
CREATE TABLE IF NOT EXISTS items (
    sku TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    available_qty INT NOT NULL CHECK (available_qty >= 0)
);

INSERT INTO items (sku, name, available_qty)
VALUES
    ('SKU-PHONE', 'Flash-Sale Smartphone', 1000),
    ('SKU-LAPTOP', 'Developer Laptop', 500),
    ('SKU-HEADPHONES', 'Wireless Headphones', 2000)
ON CONFLICT (sku) DO NOTHING;
"""


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.pool = await create_db_pool()
    async with app.state.pool.acquire() as conn:
        await conn.execute(INIT_SQL)
    yield
    await app.state.pool.close()


app = FastAPI(title="Inventory Service", lifespan=lifespan)


class StockRequest(BaseModel):
    saga_id: str
    sku: str
    qty: int = Field(gt=0)


@app.get("/health")
async def health():
    return {"status": "ok", "service": "inventory"}


@app.get("/items/{sku}")
async def get_item(sku: str):
    row = await app.state.pool.fetchrow(
        "SELECT sku, name, available_qty FROM items WHERE sku = $1", sku
    )
    if not row:
        raise HTTPException(status_code=404, detail="SKU not found")
    return dict(row)


@app.post("/reserve")
async def reserve_stock(req: StockRequest):
    row = await app.state.pool.fetchrow(
        """
        UPDATE items
        SET available_qty = available_qty - $2
        WHERE sku = $1 AND available_qty >= $2
        RETURNING sku, available_qty
        """,
        req.sku,
        req.qty,
    )
    if not row:
        raise HTTPException(status_code=409, detail="Insufficient stock or unknown SKU")
    return {"saga_id": req.saga_id, "sku": row["sku"], "remaining": row["available_qty"]}


@app.post("/release")
async def release_stock(req: StockRequest):
    row = await app.state.pool.fetchrow(
        """
        UPDATE items
        SET available_qty = available_qty + $2
        WHERE sku = $1
        RETURNING sku, available_qty
        """,
        req.sku,
        req.qty,
    )
    if not row:
        raise HTTPException(status_code=404, detail="SKU not found")
    return {"saga_id": req.saga_id, "sku": row["sku"], "remaining": row["available_qty"]}
