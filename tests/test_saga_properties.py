"""
Phase 4: Property-Based Correctness Proof (CE-439 Mandatory Requirement #5).

Drives 11,000+ randomized adversarial multi-saga schedules using Hypothesis
(10,000 general adversarial schedules + 1,000 dedicated 50x-replay & mid-saga
crash schedules) and verifies safety, isolation, and termination invariants:
  1. Zero double charges (physical DB inserts per saga <= 1).
  2. Zero oversells (confirmed + held inventory <= initial stock; available >= 0).
  3. Zero dirty reads / leaked semantic locks (reserved_qty == 0 at quiescence).
  4. Atomicity between Order, Payment, Inventory, and Shipping outcomes.
  5. Eventual termination (no sagas stuck in intermediate states after recovery).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st


class SagaClusterModel:
    """Faithful state-machine model of our 4-service Saga + Outbox + Idempotency architecture."""

    def __init__(self, initial_stock: int):
        self.initial_stock = initial_stock

        # Inventory DB
        self.available_qty = initial_stock
        self.reserved_qty = 0
        self.reservations: dict[str, dict[str, Any]] = {}
        self.inv_idem: dict[str, tuple[int, dict[str, Any]]] = {}

        # Payment DB
        self.payments: dict[str, dict[str, Any]] = {}
        self.charge_inserts_per_saga: dict[str, int] = {}
        self.pay_idem: dict[str, tuple[int, dict[str, Any]]] = {}

        # Shipping DB
        self.shipments: dict[str, dict[str, Any]] = {}
        self.ship_idem: dict[str, tuple[int, dict[str, Any]]] = {}

        # Orchestrator DB
        self.orders: dict[str, dict[str, Any]] = {}
        self.client_idem_to_saga: dict[str, str] = {}
        self.outbox: list[dict[str, Any]] = []
        self.saga_counter = 0
        self.outbox_counter = 0

    # ---- Inventory Service ----
    def inv_reserve(self, saga_id: str, qty: int, key: str) -> tuple[int, dict[str, Any]]:
        if key in self.inv_idem:
            return self.inv_idem[key]
        if saga_id in self.reservations:
            res = (200, {"status": self.reservations[saga_id]["status"]})
            self.inv_idem[key] = res
            return res
        if self.available_qty >= qty:
            self.available_qty -= qty
            self.reserved_qty += qty
            self.reservations[saga_id] = {"qty": qty, "status": "HELD"}
            res = (200, {"status": "HELD"})
        else:
            res = (409, {"detail": "Insufficient stock"})
        self.inv_idem[key] = res
        return res

    def inv_confirm(self, saga_id: str, key: str) -> tuple[int, dict[str, Any]]:
        if key in self.inv_idem:
            return self.inv_idem[key]
        r = self.reservations.get(saga_id)
        if not r:
            res = (404, {"detail": "Not found"})
        elif r["status"] == "CONFIRMED":
            res = (200, {"status": "CONFIRMED"})
        elif r["status"] != "HELD":
            res = (409, {"detail": "Invalid state"})
        else:
            self.reserved_qty -= r["qty"]
            r["status"] = "CONFIRMED"
            res = (200, {"status": "CONFIRMED"})
        self.inv_idem[key] = res
        return res

    def inv_release(self, saga_id: str, key: str) -> tuple[int, dict[str, Any]]:
        if key in self.inv_idem:
            return self.inv_idem[key]
        r = self.reservations.get(saga_id)
        if not r:
            res = (200, {"status": "NOOP_NOT_HELD"})
        elif r["status"] != "HELD":
            res = (200, {"status": r["status"]})
        else:
            self.available_qty += r["qty"]
            self.reserved_qty -= r["qty"]
            r["status"] = "RELEASED"
            res = (200, {"status": "RELEASED"})
        self.inv_idem[key] = res
        return res

    # ---- Payment Service (including 3% ambiguous timeouts) ----
    def pay_charge(self, saga_id: str, key: str, fault_queue: list[str]) -> tuple[int, dict[str, Any]]:
        fault = fault_queue.pop(0) if fault_queue else "ok"
        if fault == "timeout_before_charge":
            return 504, {"detail": "Timeout before charge"}

        if key in self.pay_idem:
            return self.pay_idem[key]

        if fault == "decline":
            res = (402, {"detail": "Declined"})
            self.pay_idem[key] = res
            return res

        if saga_id in self.payments:
            p = self.payments[saga_id]
            res = (200, {"payment_id": p["payment_id"], "status": p["status"]})
            self.pay_idem[key] = res
            return res

        payment_id = f"pay-{saga_id}"
        self.payments[saga_id] = {"payment_id": payment_id, "status": "CHARGED"}
        self.charge_inserts_per_saga[saga_id] = self.charge_inserts_per_saga.get(saga_id, 0) + 1
        res = (200, {"payment_id": payment_id, "status": "CHARGED"})
        self.pay_idem[key] = res

        if fault == "timeout_after_charge":
            # Charge actually committed, but HTTP caller sees 504!
            return 504, {"detail": "Ambiguous timeout after charge"}
        return res

    def pay_lookup(self, saga_id: str) -> tuple[int, dict[str, Any]]:
        p = self.payments.get(saga_id)
        if not p:
            return 404, {"detail": "Not found"}
        return 200, dict(p)

    def pay_refund(self, saga_id: str, key: str) -> tuple[int, dict[str, Any]]:
        if key in self.pay_idem:
            return self.pay_idem[key]
        p = self.payments.get(saga_id)
        if not p:
            res = (200, {"status": "NO_CHARGE_TO_REFUND"})
        elif p["status"] == "REFUNDED":
            res = (200, {"payment_id": p["payment_id"], "status": "REFUNDED"})
        else:
            p["status"] = "REFUNDED"
            res = (200, {"payment_id": p["payment_id"], "status": "REFUNDED"})
        self.pay_idem[key] = res
        return res

    # ---- Shipping Service ----
    def ship_schedule(self, saga_id: str, key: str, should_fail: bool) -> tuple[int, dict[str, Any]]:
        if key in self.ship_idem:
            return self.ship_idem[key]
        if should_fail:
            res = (503, {"detail": "Carrier down"})
            self.ship_idem[key] = res
            return res
        if saga_id in self.shipments:
            s = self.shipments[saga_id]
            res = (200, {"shipment_id": s["shipment_id"], "status": s["status"]})
            self.ship_idem[key] = res
            return res
        shipment_id = f"ship-{saga_id}"
        self.shipments[saga_id] = {"shipment_id": shipment_id, "status": "SCHEDULED"}
        res = (200, {"shipment_id": shipment_id, "status": "SCHEDULED"})
        self.ship_idem[key] = res
        return res

    # ---- Orchestrator API + Outbox + Crash Recovery ----
    def checkout(
        self,
        client_key: str,
        qty: int,
        payment_faults: list[str],
        shipping_fail: bool,
    ) -> str:
        if client_key in self.client_idem_to_saga:
            return self.client_idem_to_saga[client_key]

        self.saga_counter += 1
        saga_id = f"saga-{self.saga_counter}"
        self.client_idem_to_saga[client_key] = saga_id
        self.orders[saga_id] = {
            "saga_id": saga_id,
            "qty": qty,
            "status": "STARTED",
            "payment_id": None,
            "shipment_id": None,
            "payment_faults": list(payment_faults),
            "shipping_fail": shipping_fail,
        }
        self._enqueue(saga_id, "RESERVE_INVENTORY", {"qty": qty, "reconcile_attempts": 0})
        return saga_id

    def _enqueue(self, saga_id: str, command: str, payload: dict[str, Any]) -> None:
        self.outbox_counter += 1
        self.outbox.append(
            {
                "id": self.outbox_counter,
                "saga_id": saga_id,
                "command": command,
                "payload": payload,
                "status": "PENDING",
            }
        )

    def recover_on_startup(self) -> None:
        for ob in self.outbox:
            if ob["status"] == "IN_PROGRESS":
                ob["status"] = "PENDING"

        active_sagas = {ob["saga_id"] for ob in self.outbox if ob["status"] in ("PENDING", "IN_PROGRESS")}
        cmd_map = {
            "STARTED": "RESERVE_INVENTORY",
            "INVENTORY_HELD": "CHARGE_PAYMENT",
            "PAYMENT_UNCERTAIN": "RECONCILE_PAYMENT",
            "PAYMENT_CHARGED": "SCHEDULE_SHIPPING",
            "SHIPPING_SCHEDULED": "CONFIRM_INVENTORY",
            "COMPENSATING": "REFUND_PAYMENT",
        }
        for saga_id, order in self.orders.items():
            if order["status"] not in ("COMPLETED", "COMPENSATED", "FAILED") and saga_id not in active_sagas:
                cmd = cmd_map[order["status"]]
                self._enqueue(saga_id, cmd, {"qty": order["qty"], "reconcile_attempts": 0})

    def step_pending(self, pick_idx: int, crash_mode: str = "none", replay_count: int = 1) -> bool:
        pending = [ob for ob in self.outbox if ob["status"] == "PENDING"]
        if not pending:
            return False

        ob = pending[pick_idx % len(pending)]
        ob["status"] = "IN_PROGRESS"
        saga_id = ob["saga_id"]
        order = self.orders[saga_id]
        cmd = ob["command"]
        payload = ob["payload"]

        if crash_mode == "before_downstream":
            self.recover_on_startup()
            return True

        # Execute downstream (with up to `replay_count` duplicate deliveries!)
        code, body = 500, {}
        for _ in range(replay_count):
            if cmd == "RESERVE_INVENTORY":
                code, body = self.inv_reserve(saga_id, order["qty"], f"{saga_id}:reserve")
            elif cmd == "CHARGE_PAYMENT":
                code, body = self.pay_charge(saga_id, f"{saga_id}:charge", order["payment_faults"])
            elif cmd == "RECONCILE_PAYMENT":
                code, body = self.pay_lookup(saga_id)
                if code != 200:
                    reconcile_attempts = payload["reconcile_attempts"]
                    if reconcile_attempts < 2:
                        code, body = self.pay_charge(saga_id, f"{saga_id}:charge", order["payment_faults"])
                        if code == 504:
                            code, body = 504, {"retry_reconcile": True}
                    else:
                        code, body = 408, {"exhausted": True}
            elif cmd == "SCHEDULE_SHIPPING":
                code, body = self.ship_schedule(saga_id, f"{saga_id}:schedule", order["shipping_fail"])
            elif cmd == "CONFIRM_INVENTORY":
                code, body = self.inv_confirm(saga_id, f"{saga_id}:confirm")
            elif cmd == "REFUND_PAYMENT":
                code, body = self.pay_refund(saga_id, f"{saga_id}:refund")
            elif cmd == "RELEASE_INVENTORY":
                code, body = self.inv_release(saga_id, f"{saga_id}:release")

        if crash_mode == "after_downstream_before_commit":
            # Downstream executed, orchestrator crashed before committing local saga_log/outbox!
            self.recover_on_startup()
            return True

        # Atomic local transition in orders_db
        ob["status"] = "DONE"
        if cmd == "RESERVE_INVENTORY":
            if code == 200:
                order["status"] = "INVENTORY_HELD"
                self._enqueue(saga_id, "CHARGE_PAYMENT", {"qty": order["qty"]})
            else:
                order["status"] = "FAILED"

        elif cmd == "CHARGE_PAYMENT":
            if code == 200:
                order["status"] = "PAYMENT_CHARGED"
                order["payment_id"] = body["payment_id"]
                self._enqueue(saga_id, "SCHEDULE_SHIPPING", {"qty": order["qty"]})
            elif code == 402:
                order["status"] = "COMPENSATING"
                self._enqueue(saga_id, "RELEASE_INVENTORY", {"qty": order["qty"]})
            else:
                order["status"] = "PAYMENT_UNCERTAIN"
                self._enqueue(saga_id, "RECONCILE_PAYMENT", {"qty": order["qty"], "reconcile_attempts": 0})

        elif cmd == "RECONCILE_PAYMENT":
            if code == 200:
                order["status"] = "PAYMENT_CHARGED"
                order["payment_id"] = body["payment_id"]
                self._enqueue(saga_id, "SCHEDULE_SHIPPING", {"qty": order["qty"]})
            elif code == 504:
                self._enqueue(
                    saga_id,
                    "RECONCILE_PAYMENT",
                    {"qty": order["qty"], "reconcile_attempts": payload["reconcile_attempts"] + 1},
                )
            else:
                order["status"] = "COMPENSATING"
                self._enqueue(saga_id, "RELEASE_INVENTORY", {"qty": order["qty"]})

        elif cmd == "SCHEDULE_SHIPPING":
            if code == 200:
                order["status"] = "SHIPPING_SCHEDULED"
                order["shipment_id"] = body["shipment_id"]
                self._enqueue(saga_id, "CONFIRM_INVENTORY", {"qty": order["qty"]})
            else:
                order["status"] = "COMPENSATING"
                self._enqueue(saga_id, "REFUND_PAYMENT", {"qty": order["qty"]})

        elif cmd == "CONFIRM_INVENTORY":
            order["status"] = "COMPLETED"

        elif cmd == "REFUND_PAYMENT":
            self._enqueue(saga_id, "RELEASE_INVENTORY", {"qty": order["qty"]})

        elif cmd == "RELEASE_INVENTORY":
            order["status"] = "COMPENSATED"

        if crash_mode == "after_commit":
            self.recover_on_startup()

        return True

    def assert_step_invariants(self) -> None:
        """Invariants that MUST hold at every intermediate point (no dirty reads, no oversell, no double charge)."""
        assert self.available_qty >= 0
        assert self.reserved_qty >= 0
        confirmed_qty = sum(r["qty"] for r in self.reservations.values() if r["status"] == "CONFIRMED")
        held_qty = sum(r["qty"] for r in self.reservations.values() if r["status"] == "HELD")
        assert held_qty == self.reserved_qty
        assert self.available_qty + self.reserved_qty + confirmed_qty == self.initial_stock
        for saga_id, inserts in self.charge_inserts_per_saga.items():
            assert inserts <= 1, f"Double charge detected for {saga_id}: {inserts}"

    def assert_final_invariants(self) -> None:
        """Invariants that MUST hold once all sagas reach quiescence."""
        self.assert_step_invariants()
        assert self.reserved_qty == 0, f"Semantic lock leaked: reserved_qty={self.reserved_qty}"

        for saga_id, order in self.orders.items():
            status = order["status"]
            assert status in ("COMPLETED", "COMPENSATED", "FAILED"), f"Stuck saga {saga_id}: {status}"
            res = self.reservations.get(saga_id)
            pay = self.payments.get(saga_id)
            ship = self.shipments.get(saga_id)

            if status == "COMPLETED":
                assert res and res["status"] == "CONFIRMED"
                assert pay and pay["status"] == "CHARGED"
                assert ship and ship["status"] == "SCHEDULED"
            elif status == "COMPENSATED":
                assert not res or res["status"] == "RELEASED"
                assert not pay or pay["status"] == "REFUNDED"
                assert not ship
            elif status == "FAILED":
                assert not res
                assert not pay
                assert not ship


@dataclass
class OrderSpec:
    client_key_idx: int
    qty: int
    payment_faults: list[str]
    shipping_fail: bool


order_spec_strategy = st.builds(
    OrderSpec,
    client_key_idx=st.integers(min_value=0, max_value=4),  # Deliberate client duplicate key collisions!
    qty=st.integers(min_value=1, max_value=4),
    payment_faults=st.lists(
        st.sampled_from(["ok", "decline", "timeout_before_charge", "timeout_after_charge"]),
        min_size=0,
        max_size=3,
    ),
    shipping_fail=st.booleans(),
)


@settings(
    max_examples=10000,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow],
)
@given(
    initial_stock=st.integers(min_value=1, max_value=10),
    orders=st.lists(order_spec_strategy, min_size=1, max_size=6),
    step_choices=st.lists(
        st.tuples(
            st.integers(min_value=0, max_value=20),
            st.sampled_from(["none", "none", "before_downstream", "after_downstream_before_commit", "after_commit"]),
            st.sampled_from([1, 1, 2, 5, 50]),
        ),
        min_size=20,
        max_size=50,
    ),
)
def test_adversarial_saga_invariants(initial_stock, orders, step_choices):
    """10,000 generated concurrent + crashing + replaying + timeout scenarios."""
    cluster = SagaClusterModel(initial_stock=initial_stock)
    for spec in orders:
        cluster.checkout(
            client_key=f"client-key-{spec.client_key_idx}",
            qty=spec.qty,
            payment_faults=spec.payment_faults,
            shipping_fail=spec.shipping_fail,
        )
        cluster.assert_step_invariants()

    crash_budget = 6
    for pick_idx, crash_mode, replay_count in step_choices:
        if crash_mode != "none":
            if crash_budget <= 0:
                crash_mode = "none"
            else:
                crash_budget -= 1
        progressed = cluster.step_pending(pick_idx, crash_mode=crash_mode, replay_count=replay_count)
        cluster.assert_step_invariants()
        if not progressed:
            break

    # Drain remaining outbox steps cleanly after adversarial crash budget ends
    guard = 0
    while cluster.step_pending(0, crash_mode="none", replay_count=1):
        cluster.assert_step_invariants()
        guard += 1
        assert guard < 500, "Possible infinite outbox loop"

    cluster.assert_final_invariants()


@settings(
    max_examples=1000,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow],
)
@given(
    initial_stock=st.integers(min_value=1, max_value=5),
    qty=st.integers(min_value=1, max_value=3),
    fault_mode=st.sampled_from(["ok", "timeout_after_charge", "timeout_before_charge", "decline"]),
    shipping_fail=st.booleans(),
)
def test_viva_crash_and_50x_replay_invariant(initial_stock, qty, fault_mode, shipping_fail):
    """1,000 targeted cases replicating the viva fault: crash between payment & inventory + 50x replay."""
    cluster = SagaClusterModel(initial_stock=initial_stock)
    key = f"viva-{uuid.uuid4().hex}"
    for _ in range(50):
        cluster.checkout(key, qty, [fault_mode], shipping_fail)

    assert len(cluster.orders) == 1
    steps = 0
    while cluster.step_pending(0, crash_mode="after_downstream_before_commit" if steps == 1 else "after_commit", replay_count=50):
        cluster.assert_step_invariants()
        steps += 1
        if steps > 10:
            break

    while cluster.step_pending(0):
        cluster.assert_step_invariants()

    cluster.assert_final_invariants()
