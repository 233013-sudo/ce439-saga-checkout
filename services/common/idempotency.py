import json
from collections.abc import Awaitable, Callable
from typing import Any

import asyncpg


async def run_idempotent(
    conn: asyncpg.Connection,
    key: str,
    fn: Callable[[asyncpg.Connection], Awaitable[tuple[int, dict[str, Any]]]],
) -> tuple[int, dict[str, Any], bool]:
    """
    Execute `fn(conn)` at most once for `key` inside a single DB transaction.

    Uses pg_advisory_xact_lock so concurrent duplicate replays wait and read
    the stored response instead of causing unique-constraint failures.
    Returns (status_code, response_body, was_replayed).
    """
    async with conn.transaction():
        await conn.execute("SELECT pg_advisory_xact_lock(hashtext($1))", key)
        existing = await conn.fetchrow(
            "SELECT status_code, response_body FROM idempotency_keys WHERE key = $1",
            key,
        )
        if existing:
            body = existing["response_body"]
            if isinstance(body, str):
                body = json.loads(body)
            return existing["status_code"], body, True

        status_code, body = await fn(conn)
        await conn.execute(
            """
            INSERT INTO idempotency_keys (key, status_code, response_body)
            VALUES ($1, $2, $3::jsonb)
            """,
            key,
            status_code,
            json.dumps(body),
        )
        return status_code, body, False
