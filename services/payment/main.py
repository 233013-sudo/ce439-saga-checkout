import uuid
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from services.common.db import create_db_pool

INIT_SQL = """
CREATE TABLE IF NOT EXISTS payments (
    payment_id TEXT PRIMARY KEY,
    saga_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    amount NUMERIC(10, 2) NOT NULL,
    status TEXT NOT NULL,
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


app = FastAPI(title="Payment Service", lifespan=lifespan)


class ChargeRequest(BaseModel):
    saga_id: str
    user_id: str
    amount: float = Field(gt=0)


class RefundRequest(BaseModel):
    saga_id: str
    payment_id: str


@app.get("/health")
async def health():
    return {"status": "ok", "service": "payment"}


@app.post("/charge")
async def charge(req: ChargeRequest):
    payment_id = f"pay-{uuid.uuid4().hex[:12]}"
    await app.state.pool.execute(
        """
        INSERT INTO payments (payment_id, saga_id, user_id, amount, status)
        VALUES ($1, $2, $3, $4, 'CHARGED')
        """,
        payment_id,
        req.saga_id,
        req.user_id,
        req.amount,
    )
    return {"payment_id": payment_id, "saga_id": req.saga_id, "status": "CHARGED"}


@app.post("/refund")
async def refund(req: RefundRequest):
    row = await app.state.pool.fetchrow(
        """
        UPDATE payments
        SET status = 'REFUNDED'
        WHERE payment_id = $1 AND saga_id = $2
        RETURNING payment_id, status
        """,
        req.payment_id,
        req.saga_id,
    )
    if not row:
        raise HTTPException(status_code=404, detail="Payment not found")
    return {"payment_id": row["payment_id"], "saga_id": req.saga_id, "status": row["status"]}
