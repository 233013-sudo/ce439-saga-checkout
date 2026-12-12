import asyncio
import os
import asyncpg


async def create_db_pool(retries: int = 10, delay: float = 1.5) -> asyncpg.Pool:
    """Create an asyncpg connection pool with startup retries."""
    dsn = os.environ["DATABASE_URL"]
    last_error: Exception | None = None
    for _ in range(retries):
        try:
            return await asyncpg.create_pool(dsn=dsn, min_size=2, max_size=20)
        except Exception as exc:
            last_error = exc
            await asyncio.sleep(delay)
    raise RuntimeError(f"Could not connect to database: {last_error}")
