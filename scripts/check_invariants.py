"""Inspect PostgreSQL databases directly to verify zero double charges, zero oversells, and zero stuck sagas."""

import json
import subprocess


def psql(db_container: str, db_name: str, sql: str) -> str:
    cmd = [
        "docker",
        "exec",
        db_container,
        "psql",
        "-U",
        "app",
        "-d",
        db_name,
        "-t",
        "-A",
        "-c",
        sql,
    ]
    return subprocess.check_output(cmd, text=True).strip()


def check_all() -> dict:
    double_charges = int(
        psql(
            "saga-checkout-cep-payments-db-1",
            "payments_db",
            "SELECT COUNT(*) FROM (SELECT saga_id FROM payments GROUP BY saga_id HAVING COUNT(*) > 1) t;",
        )
    )
    negative_stock = int(
        psql(
            "saga-checkout-cep-inventory-db-1",
            "inventory_db",
            "SELECT COUNT(*) FROM items WHERE available_qty < 0 OR reserved_qty < 0;",
        )
    )
    leaked_locks = int(
        psql(
            "saga-checkout-cep-inventory-db-1",
            "inventory_db",
            "SELECT COALESCE(SUM(reserved_qty), 0) FROM items;",
        )
    )
    stuck_orch_sagas = int(
        psql(
            "saga-checkout-cep-orders-db-1",
            "orders_db",
            "SELECT COUNT(*) FROM orders WHERE saga_id LIKE 'saga-%' AND status NOT IN ('COMPLETED','COMPENSATED','FAILED');",
        )
    )
    total_orders = int(
        psql(
            "saga-checkout-cep-orders-db-1",
            "orders_db",
            "SELECT COUNT(*) FROM orders;",
        )
    )
    total_charged = int(
        psql(
            "saga-checkout-cep-payments-db-1",
            "payments_db",
            "SELECT COUNT(*) FROM payments WHERE status = 'CHARGED';",
        )
    )
    total_refunded = int(
        psql(
            "saga-checkout-cep-payments-db-1",
            "payments_db",
            "SELECT COUNT(*) FROM payments WHERE status = 'REFUNDED';",
        )
    )
    return {
        "total_orders": total_orders,
        "total_charged": total_charged,
        "total_refunded": total_refunded,
        "double_charges": double_charges,
        "negative_stock_rows": negative_stock,
        "leaked_semantic_locks": leaked_locks,
        "stuck_orchestration_sagas": stuck_orch_sagas,
    }


if __name__ == "__main__":
    report = check_all()
    print(json.dumps(report, indent=2))
    assert report["double_charges"] == 0, "DOUBLE CHARGE DETECTED!"
    assert report["negative_stock_rows"] == 0, "NEGATIVE INVENTORY DETECTED!"
    assert report["leaked_semantic_locks"] == 0, "SEMANTIC LOCK LEAKED!"
    assert report["stuck_orchestration_sagas"] == 0, "STUCK ORCHESTRATION SAGA DETECTED!"
    print("INVARIANTS OK: 0 double charges, 0 oversells, 0 leaked locks, 0 stuck sagas.")
