import uuid
from contextlib import asynccontextmanager
from fastapi import FastAPI
from pydantic import BaseModel, Field

from services.common.db import create_db_pool

INIT_SQL = """
CREATE TABLE IF NOT EXISTS shipments (
    shipment_id TEXT PRIMARY KEY,
    saga_id TEXT NOT NULL,
    sku TEXT NOT NULL,
    qty INT NOT NULL,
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


app = FastAPI(title="Shipping Service", lifespan=lifespan)


class ScheduleRequest(BaseModel):
    saga_id: str
    sku: str
    qty: int = Field(gt=0)


@app.get("/health")
async def health():
    return {"status": "ok", "service": "shipping"}


@app.post("/schedule")
async def schedule_shipment(req: ScheduleRequest):
    shipment_id = f"ship-{uuid.uuid4().hex[:12]}"
    await app.state.pool.execute(
        """
        INSERT INTO shipments (shipment_id, saga_id, sku, qty, status)
        VALUES ($1, $2, $3, $4, 'SCHEDULED')
        """,
        shipment_id,
        req.saga_id,
        req.sku,
        req.qty,
    )
    return {"shipment_id": shipment_id, "saga_id": req.saga_id, "status": "SCHEDULED"}
