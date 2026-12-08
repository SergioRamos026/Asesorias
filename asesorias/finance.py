"""Accounts receivable, cash, and credit balances for Asesorias.

Allocations and credit movements are append-only. Every receipt is conserved
across its current allocations, available credit, and cash refunds.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .db import Database


_CASH_METHODS = ("Efectivo", "Transferencia bancaria", "Saldo a favor", "Otros")
_STANDALONE_DEPOSIT = "Anticipo"
_UNUSED_CREDIT = "Saldo del pago pendiente de aplicar"


def _amount(value: int, *, allow_zero: bool = False) -> int:
    minimum = 0 if allow_zero else 1
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        if allow_zero:
            raise ValueError("El importe debe ser un número entero de centavos mayor o igual a cero.")
        raise ValueError("El importe debe ser mayor a cero y expresarse en centavos enteros.")
    # Keep arithmetic that is written to SQLite within signed 64-bit integers.
    if value > 9_000_000_000_000_000:
        raise ValueError("El importe supera el máximo admitido.")
    return value


def _text(value: str, label: str) -> str:
    result = (value or "").strip()
    if not result:
        raise ValueError(f"Indique {label}.")
    return result


def _day(value: date | str | None) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    try:
        return date.fromisoformat(value).isoformat()
    except (TypeError, ValueError) as exc:
        raise ValueError("La fecha debe ser válida.") from exc


def _period(start, end, date_column: str) -> tuple[list[str], list[object]]:
    lower, upper = _day(start), _day(end)
    if lower and upper and lower > upper:
        raise ValueError("La fecha inicial debe ser anterior o igual a la fecha final.")
    clauses, values = [], []
    if lower:
        clauses.append(f"{date_column} >= ?")
        values.append(lower)
    if upper:
        clauses.append(f"{date_column} <= ?")
        values.append(upper + "T23:59:59.999999")
    return clauses, values


def _filters(
    alias: str,
    start=None,
    end=None,
    *,
    date_column="occurred_at",
    student_id=None,
    group_id=None,
    topic_id=None,
    modality=None,
    method=None,
    session_id=None,
    for_charge=False,
) -> tuple[str, list[object]]:
    clauses, values = _period(start, end, date_column)
    for column, value in (
        (f"{alias}.student_id", student_id),
        (f"{alias}.session_id", session_id),
        ("s.group_id", group_id),
        ("s.modality", modality or None),
    ):
        if value is not None:
            clauses.append(f"{column} = ?")
            values.append(value)
    if topic_id is not None:
        clauses.append("EXISTS (SELECT 1 FROM session_topics st WHERE st.session_id = s.id AND st.topic_id = ?)")
        values.append(topic_id)
    if method:
        if for_charge and method.casefold() == "saldo a favor":
            clauses.append(
                f"EXISTS (SELECT 1 FROM payment_allocations pa WHERE pa.charge_id = {alias}.id "
                "AND pa.kind = 'credit')"
            )
        elif for_charge:
            clauses.append(
                f"EXISTS (SELECT 1 FROM payment_allocations pa JOIN payments p ON p.id = pa.payment_id "
                f"WHERE pa.charge_id = {alias}.id AND p.method = ? COLLATE NOCASE "
                "GROUP BY pa.payment_id HAVING SUM(pa.amount_cents) > 0)"
            )
            values.append(method)
        else:
            clauses.append(f"{alias}.method = ? COLLATE NOCASE")
            values.append(method)
    return (" AND ".join(clauses) or "1 = 1", values)


class Finance:
    def __init__(self, db: Database):
        self.db = db

    def _timestamp(self, value: datetime | date | str | None = None) -> str:
        if value is None:
            return self.db.now().isoformat(timespec="seconds")
        try:
            timestamp = value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
        except (TypeError, ValueError) as exc:
            raise ValueError("Indique una fecha y hora válidas.") from exc
        if timestamp.tzinfo is not None:
            raise ValueError("Indique la fecha y hora de la zona configurada en Asesorias.")
        return timestamp.isoformat(timespec="seconds")

    def _method(self, method: str) -> str:
        name = _text(method, "el método de pago")
        if name.casefold() == "saldo a favor":
            raise ValueError("Use la operación Aplicar saldo a favor para evitar duplicar el ingreso.")
        methods = self.db.get_setting("payment_methods", list(_CASH_METHODS))
        for option in methods:
            if option.casefold() == name.casefold():
                return option
        raise ValueError("El método de pago debe estar registrado en Configuración.")

    @staticmethod
    def _student(conn, student_id: int):
        student = conn.execute("SELECT * FROM students WHERE id = ?", (student_id,)).fetchone()
        if student is None:
            raise ValueError("El alumno seleccionado no existe.")
        return student

    @staticmethod
    def _charge(conn, charge_id: int):
        charge = conn.execute("SELECT * FROM finance_charge_balances WHERE id = ?", (charge_id,)).fetchone()
        if charge is None:
            raise ValueError("El cargo seleccionado no existe.")
        return charge

    @staticmethod
    def _charge_by_session(conn, session_id: int, student_id: int):
        return conn.execute(
            "SELECT * FROM finance_charge_balances WHERE session_id = ? AND student_id = ?",
            (session_id, student_id),
        ).fetchone()

    def charge_for(self, session_id: int, student_id: int) -> dict | None:
        row = self.db.one(
            "SELECT * FROM finance_charge_balances WHERE session_id = ? AND student_id = ?",
            (session_id, student_id),
        )
        return dict(row) if row else None

    def sync_charge_in(self, conn, session_id: int, student_id: int, price_cents: int, reason: str) -> int:
        """Create or update a confirmed participant's charge in the caller's transaction."""
        amount = _amount(price_cents, allow_zero=True)
        reason = _text(reason, "el motivo del cambio de tarifa")
        charge = self._charge_by_session(conn, session_id, student_id)
        if charge is not None:
            return self._set_charge(conn, charge, amount, reason, "reprice")
        cursor = conn.execute(
            "INSERT INTO charges (session_id, student_id, amount_cents, created_at) VALUES (?, ?, ?, ?)",
            (session_id, student_id, amount, self._timestamp()),
        )
        self.db.audit("create", "charge", cursor.lastrowid, {"amount_cents": amount, "reason": reason})
        return cursor.lastrowid

    def sync_session_charges(self, conn, session_id: int, participant_prices: dict[int, int], reason: str) -> None:
        """Synchronize active charges; require settlement before removing a prepaid participant."""
        existing = conn.execute(
            "SELECT student_id, amount_cents FROM charges WHERE session_id = ?",
            (session_id,),
        )
        for row in existing.fetchall():
            if row["student_id"] not in participant_prices and row["amount_cents"]:
                self.sync_charge_in(conn, session_id, row["student_id"], 0, reason)
        for student_id, price in participant_prices.items():
            self.sync_charge_in(conn, session_id, student_id, price, reason)

    def _set_charge(self, conn, charge, amount: int, reason: str, kind: str, *, timestamp=None) -> int:
        if amount < charge["applied_cents"]:
            raise ValueError(
                "El importe nuevo es menor al pago aplicado. Registre primero un reembolso "
                "o convierta el excedente en saldo a favor."
            )
        old = charge["amount_cents"]
        if amount != old:
            now = timestamp or self._timestamp()
            conn.execute("UPDATE charges SET amount_cents = ? WHERE id = ?", (amount, charge["id"]))
            conn.execute(
                "UPDATE session_participants SET price_cents = ? WHERE session_id = ? AND student_id = ?",
                (amount, charge["session_id"], charge["student_id"]),
            )
            conn.execute(
                """
                INSERT INTO charge_adjustments (charge_id, previous_cents, new_cents, kind, reason, occurred_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (charge["id"], old, amount, kind, reason, now),
            )
            self.db.audit(
                "adjust", "charge", charge["id"],
                {"previous_cents": old, "new_cents": amount, "kind": kind, "reason": reason},
            )
        return charge["id"]

    def adjust_charge_in(self, conn, session_id: int, student_id: int, new_amount: int, reason: str) -> int:
        amount = _amount(new_amount, allow_zero=True)
        reason = _text(reason, "el motivo del ajuste de importe")
        charge = self._charge_by_session(conn, session_id, student_id)
        if charge is None:
            raise ValueError("El alumno no tiene un cargo asociado a esta sesión.")
        return self._set_charge(conn, charge, amount, reason, "manual")

    def adjust_charge(self, session_id: int, student_id: int, new_amount: int, reason: str) -> int:
        with self.db.transaction() as conn:
            return self.adjust_charge_in(conn, session_id, student_id, new_amount, reason)

    @staticmethod
    def _allocate(conn, payment_id: int, charge_id: int, amount: int, kind: str, timestamp: str) -> None:
        conn.execute(
            """
            INSERT INTO payment_allocations (payment_id, charge_id, amount_cents, kind, occurred_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (payment_id, charge_id, amount, kind, timestamp),
        )

    @staticmethod
    def _credit(conn, payment_id, charge_id, amount, kind, reason, timestamp) -> None:
        conn.execute(
            """
            INSERT INTO credit_movements (payment_id, charge_id, amount_cents, kind, reason, occurred_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (payment_id, charge_id, amount, kind, reason, timestamp),
        )

    def receive_payment(
        self, student_id: int, amount_cents: int, method: str, *,
        charge_id: int | None = None, concept: str = "", notes: str = "", occurred_at=None,
    ) -> int:
        amount = _amount(amount_cents)
        method = self._method(method)
        timestamp = self._timestamp(occurred_at)
        with self.db.transaction() as conn:
            self._student(conn, student_id)
            charge = self._charge(conn, charge_id) if charge_id is not None else None
            if charge is not None and charge["student_id"] != student_id:
                raise ValueError("El cargo seleccionado pertenece a otro alumno.")
            applied = min(amount, charge["pending_cents"]) if charge else 0
            credit = amount - applied
            session_id = charge["session_id"] if charge else None
            concept = concept.strip() or ("Pago de asesoría" if charge else _STANDALONE_DEPOSIT)
            payment_id = conn.execute(
                """
                INSERT INTO payments
                    (student_id, session_id, amount_cents, initial_credit_cents, method, concept, notes, occurred_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (student_id, session_id, amount, credit, method, concept, notes.strip(), timestamp),
            ).lastrowid
            if applied:
                self._allocate(conn, payment_id, charge_id, applied, "direct", timestamp)
            if credit:
                self._credit(conn, payment_id, charge_id, credit, "credit_granted", _UNUSED_CREDIT, timestamp)
            self.db.audit(
                "receive", "payment", payment_id,
                {"student_id": student_id, "charge_id": charge_id, "amount_cents": amount, "method": method},
            )
            return payment_id

    @staticmethod
    def _take_funds(rows, amount: int) -> list[tuple[int, int]]:
        """Allocate a requested amount using the oldest available receipts first."""
        if sum(row["available_cents"] for row in rows) < amount:
            raise ValueError("El importe supera los fondos disponibles para esta operación.")
        taken = []
        outstanding = amount
        for row in rows:
            if not outstanding:
                break
            used = min(outstanding, row["available_cents"])
            taken.append((row["payment_id"], used))
            outstanding -= used
        return taken

    def _available_funds(self, conn, table, account_column, account_id, amount, timestamp):
        """Find the earliest receipts whose balances cover a new movement.

        When a refund is dated retroactively, the available portion must also
        have remained unspent after that date.
        """
        rows = conn.execute(
            f"""
            SELECT p.id AS payment_id, entry.amount_cents, entry.occurred_at
            FROM payments p JOIN {table} entry ON entry.payment_id = p.id
            WHERE {account_column} = ? AND p.occurred_at <= ?
            ORDER BY p.occurred_at, p.id, entry.occurred_at, entry.id
            """,
            (account_id, timestamp),
        )
        balances = {}
        available = {}
        for row in rows:
            payment_id = row["payment_id"]
            balance = balances.get(payment_id, 0) + row["amount_cents"]
            balances[payment_id] = balance
            if row["occurred_at"] <= timestamp:
                available[payment_id] = balance
            else:
                available[payment_id] = min(available.get(payment_id, 0), balance)
        return self._take_funds(
            [{"payment_id": payment_id, "available_cents": value}
             for payment_id, value in available.items() if value > 0],
            amount,
        )

    def _credit_sources(self, conn, student_id: int, amount: int, timestamp: str) -> list[tuple[int, int]]:
        return self._available_funds(conn, "credit_movements", "p.student_id", student_id, amount, timestamp)

    def apply_credit(self, student_id: int, charge_id: int, amount_cents: int, reason: str = "") -> None:
        amount = _amount(amount_cents)
        reason = reason.strip() or "Aplicación de saldo a una asesoría"
        timestamp = self._timestamp()
        with self.db.transaction() as conn:
            charge = self._charge(conn, charge_id)
            if charge["student_id"] != student_id:
                raise ValueError("El saldo a favor y el cargo deben pertenecer al mismo alumno.")
            if amount > charge["pending_cents"]:
                raise ValueError("El importe supera el adeudo pendiente de la sesión.")
            funds = self._credit_sources(conn, student_id, amount, timestamp)
            for payment_id, portion in funds:
                self._credit(conn, payment_id, charge_id, -portion, "credit_applied", reason, timestamp)
                self._allocate(conn, payment_id, charge_id, portion, "credit", timestamp)
            self.db.audit("apply_credit", "charge", charge_id, {"amount_cents": amount, "reason": reason})

    def _release_allocations(self, conn, charge, amount: int, kind: str, timestamp: str) -> list[tuple[int, int]]:
        funds = self._available_funds(conn, "payment_allocations", "entry.charge_id", charge["id"], amount, timestamp)
        for payment_id, portion in funds:
            self._allocate(conn, payment_id, charge["id"], -portion, kind, timestamp)
        return funds

    def release_to_credit_in(self, conn, charge_id: int, amount_cents: int, reason: str, *, reduce_charge=True) -> None:
        amount = _amount(amount_cents)
        reason = _text(reason, "el motivo para devolver el importe a saldo a favor")
        charge = self._charge(conn, charge_id)
        timestamp = self._timestamp()
        funds = self._release_allocations(conn, charge, amount, "release", timestamp)
        for payment_id, portion in funds:
            self._credit(conn, payment_id, charge_id, portion, "credit_granted", reason, timestamp)
        if reduce_charge:
            self._set_charge(
                conn, self._charge(conn, charge_id), charge["amount_cents"] - amount, reason, "credit",
                timestamp=timestamp,
            )
        self.db.audit("release_to_credit", "charge", charge_id, {"amount_cents": amount, "reason": reason})

    def release_to_credit(self, charge_id: int, amount_cents: int, reason: str, *, reduce_charge=True) -> None:
        with self.db.transaction() as conn:
            self.release_to_credit_in(conn, charge_id, amount_cents, reason, reduce_charge=reduce_charge)

    def refund_in(
        self, conn, student_id: int, amount_cents: int, method: str | None, reason: str, *,
        charge_id: int | None = None, reduce_charge=True, occurred_at=None,
    ) -> list[int]:
        amount = _amount(amount_cents)
        reason = _text(reason, "el motivo del reembolso")
        method = self._method(method) if method else None
        timestamp = self._timestamp(occurred_at)
        self._student(conn, student_id)
        charge = self._charge(conn, charge_id) if charge_id is not None else None
        if charge is not None and charge["student_id"] != student_id:
            raise ValueError("El cargo pertenece a otro alumno.")
        if charge is not None:
            funds = self._release_allocations(conn, charge, amount, "refund", timestamp)
        else:
            funds = self._credit_sources(conn, student_id, amount, timestamp)
        refund_ids = []
        for payment_id, portion in funds:
            original_method = conn.execute("SELECT method FROM payments WHERE id = ?", (payment_id,)).fetchone()["method"]
            if charge is None:
                self._credit(conn, payment_id, None, -portion, "credit_refunded", reason, timestamp)
            refund_id = conn.execute(
                """
                INSERT INTO refunds (payment_id, charge_id, amount_cents, method, reason, occurred_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (payment_id, charge_id, portion, method or original_method, reason, timestamp),
            ).lastrowid
            self.db.audit(
                "refund", "refund", refund_id,
                {"payment_id": payment_id, "charge_id": charge_id, "amount_cents": portion, "reason": reason},
            )
            refund_ids.append(refund_id)
        if charge is not None and reduce_charge:
            self._set_charge(
                conn, self._charge(conn, charge_id), charge["amount_cents"] - amount, reason, "refund",
                timestamp=timestamp,
            )
        return refund_ids

    def refund(
        self, student_id: int, amount_cents: int, method: str | None, reason: str, *,
        charge_id: int | None = None, reduce_charge=True, occurred_at=None,
    ) -> list[int]:
        with self.db.transaction() as conn:
            return self.refund_in(
                conn, student_id, amount_cents, method, reason, charge_id=charge_id,
                reduce_charge=reduce_charge, occurred_at=occurred_at,
            )

    def _transfer(self, conn, original, target, reason: str) -> None:
        if not original["applied_cents"]:
            return
        timestamp = self._timestamp()
        funds = self._release_allocations(
            conn, original, original["applied_cents"], "transfer", timestamp,
        )
        pending = target["pending_cents"]
        for payment_id, portion in funds:
            applied = min(portion, pending)
            if applied:
                self._allocate(conn, payment_id, target["id"], applied, "transfer", timestamp)
                pending -= applied
            if portion > applied:
                self._credit(
                    conn, payment_id, target["id"], portion - applied, "credit_granted", reason, timestamp,
                )
        self.db.audit(
            "transfer", "charge", original["id"],
            {"target_charge_id": target["id"], "amount_cents": original["applied_cents"], "reason": reason},
        )

    def resolve_cancellation_in(
        self, conn, session_id: int, student_id: int, decision: str, reason: str, *,
        charge_cents: int | None = None, target_session_id: int | None = None,
        refund_method: str | None = None,
    ) -> int:
        reason = _text(reason, "el motivo de la decisión")
        charge = self._charge_by_session(conn, session_id, student_id)
        if charge is None:
            raise ValueError("El alumno no tiene un cargo asociado a esta sesión.")
        amount = 0 if charge_cents is None else _amount(charge_cents, allow_zero=True)
        if amount > charge["amount_cents"]:
            raise ValueError("El importe de cancelación supera el precio acordado.")
        if decision == "full":
            return charge["id"]
        if decision == "partial":
            if not 0 < amount < charge["amount_cents"]:
                raise ValueError("El cobro parcial debe ser mayor a cero y menor al precio acordado.")
        elif decision == "waive":
            amount = 0
        elif decision in ("refund", "credit"):
            release = max(0, charge["applied_cents"] - amount)
            if release and decision == "refund":
                self.refund_in(conn, student_id, release, refund_method, reason, charge_id=charge["id"], reduce_charge=False)
            elif release:
                self.release_to_credit_in(conn, charge["id"], release, reason, reduce_charge=False)
        elif decision == "reschedule":
            target = self._charge_by_session(conn, target_session_id, student_id)
            if not target or target["id"] == charge["id"]:
                raise ValueError("Seleccione una sesión nueva con un cargo para el mismo alumno.")
            status = conn.execute("SELECT status FROM sessions WHERE id = ?", (target_session_id,)).fetchone()["status"]
            if status not in ("pending", "confirmed"):
                raise ValueError("La nueva sesión debe estar pendiente o confirmada.")
            self._transfer(conn, charge, target, reason)
            amount = 0
        else:
            raise ValueError("Seleccione una decisión financiera para la cancelación.")
        return self._set_charge(conn, self._charge(conn, charge["id"]), amount, reason, "cancellation")

    def record_expense(
        self, category: str, concept: str, amount_cents: int, *,
        notes: str = "", occurred_at=None, session_id: int | None = None, student_id: int | None = None,
    ) -> int:
        category = _text(category, "la categoría del gasto")
        concept = _text(concept, "el concepto del gasto")
        amount = _amount(amount_cents)
        timestamp = self._timestamp(occurred_at)
        with self.db.transaction() as conn:
            expense_id = conn.execute(
                """
                INSERT INTO expenses (category, concept, amount_cents, occurred_at, notes, session_id, student_id)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (category, concept, amount, timestamp, notes.strip(), session_id, student_id),
            ).lastrowid
            self.db.audit(
                "record", "expense", expense_id,
                {"amount_cents": amount, "category": category, "concept": concept},
            )
            return expense_id

    def list_charges(self, start=None, end=None, **filters) -> list[dict]:
        where, params = _filters("c", start, end, date_column="s.starts_at", for_charge=True, **filters)
        rows = self.db.query(
            f"""
            SELECT c.*, u.name AS student_name, s.starts_at, s.status AS session_status
            FROM finance_charge_balances c
            JOIN students u ON u.id = c.student_id JOIN sessions s ON s.id = c.session_id
            WHERE {where} ORDER BY s.starts_at DESC, u.name COLLATE NOCASE, c.id DESC
            """,
            params,
        )
        return [dict(row) for row in rows]

    def list_movements(self, start=None, end=None, **filters) -> list[dict]:
        where, params = _filters("j", start, end, date_column="j.occurred_at", **filters)
        rows = self.db.query(
            f"""
            SELECT j.*, u.name AS student_name
            FROM finance_journal j
            LEFT JOIN students u ON u.id = j.student_id
            LEFT JOIN sessions s ON s.id = j.session_id
            WHERE {where}
            ORDER BY j.occurred_at DESC, j.reference_id DESC, j.kind
            """,
            params,
        )
        return [dict(row) for row in rows]

    def statement(self, student_id: int) -> dict:
        student = self._student(self.db.connection, student_id)
        charges = self.list_charges(student_id=student_id)
        credit = self.db.one(
            "SELECT COALESCE(SUM(credit_cents), 0) FROM finance_credit_balances WHERE student_id = ?",
            (student_id,),
        )[0]
        return {
            "student_id": student_id,
            "student_name": student["name"],
            "pending_cents": sum(charge["pending_cents"] for charge in charges),
            "credit_cents": credit,
            "charges": charges,
            "movements": self.list_movements(student_id=student_id),
        }

    def payment_receipt(self, payment_id: int) -> dict:
        payment = self.db.one(
            """
            SELECT p.*, u.name AS student_name, s.starts_at, b.credit_cents,
                   b.credit_cents AS remaining_credit_cents,
                   COALESCE((SELECT SUM(amount_cents) FROM payment_allocations WHERE payment_id = p.id), 0)
                       AS applied_cents,
                   COALESCE((SELECT SUM(amount_cents) FROM refunds WHERE payment_id = p.id), 0)
                       AS refunded_cents
            FROM payments p
            JOIN students u ON u.id = p.student_id
            JOIN finance_credit_balances b ON b.payment_id = p.id
            LEFT JOIN sessions s ON s.id = p.session_id
            WHERE p.id = ?
            """,
            (payment_id,),
        )
        if payment is None:
            raise ValueError("El pago seleccionado no existe.")
        receipt = dict(payment)
        if receipt["refunded_cents"] == receipt["amount_cents"]:
            receipt["status"] = "refunded"
        elif receipt["refunded_cents"]:
            receipt["status"] = "partially_refunded"
        return receipt

    def summary(self, start=None, end=None, **filters) -> dict:
        """Return cash movements by event date and the balance of services by service date.

        The credit balance is the amount outstanding at the end of the period.
        Receivable amounts are the current balance for the selected sessions.
        Charge discounts and service refunds already reduce service revenue.
        """
        events, event_params = _filters("j", start, end, date_column="j.occurred_at", **filters)
        cash = self.db.one(
            f"""
            SELECT COALESCE(SUM(CASE WHEN j.kind = 'payment' THEN j.amount_cents END), 0)
                       AS payment_received_cents,
                   COALESCE(SUM(CASE WHEN j.kind = 'payment' THEN j.initial_credit_cents END), 0)
                       AS advances_received_cents,
                   COALESCE(SUM(CASE WHEN j.kind = 'expense' THEN -j.amount_cents END), 0)
                       AS expenses_cents,
                   COALESCE(SUM(CASE WHEN j.kind = 'refund' THEN -j.amount_cents END), 0)
                       AS refunds_cents
            FROM finance_journal j LEFT JOIN sessions s ON s.id = j.session_id WHERE {events}
              AND j.kind IN ('payment', 'expense', 'refund')
            """,
            event_params,
        )
        delivered, delivered_params = _filters(
            "c", start, end, date_column="COALESCE(s.actual_end_at, s.ends_at)", for_charge=True, **filters,
        )
        services = self.db.one(
            f"""
            SELECT COALESCE(SUM(c.amount_cents), 0) AS service_revenue_cents,
                   COALESCE(SUM(MAX(c.amount_cents, sp.base_price_cents + COALESCE((
                       SELECT SUM(a.resulting_cents - a.previous_cents)
                       FROM session_adjustments a
                       WHERE a.session_id = c.session_id AND a.student_id = c.student_id
                         AND a.action = 'extension'
                   ), 0))), 0) AS gross_service_revenue_cents
            FROM charges c JOIN sessions s ON s.id = c.session_id
            JOIN session_participants sp ON sp.session_id = c.session_id AND sp.student_id = c.student_id
            WHERE {delivered} AND s.status = 'completed' AND sp.confirmed = 1
              AND NOT EXISTS (SELECT 1 FROM cancellations x WHERE x.session_id = c.session_id
                                  AND x.student_id = c.student_id)
            """,
            delivered_params,
        )
        due, due_params = _filters("c", start, end, date_column="s.starts_at", for_charge=True, **filters)
        pending = self.db.one(
            f"""
            SELECT COALESCE(SUM(c.pending_cents), 0)
            FROM finance_charge_balances c JOIN sessions s ON s.id = c.session_id WHERE {due}
            """,
            due_params,
        )[0]
        penalties, penalties_params = _filters(
            "c", start, end, date_column="(SELECT MAX(x.occurred_at) FROM cancellations x "
            "WHERE x.session_id = c.session_id AND x.student_id = c.student_id)", for_charge=True, **filters,
        )
        penalties_total = self.db.one(
            f"""
            SELECT COALESCE(SUM(c.amount_cents), 0)
            FROM charges c JOIN sessions s ON s.id = c.session_id
            WHERE {penalties}
              AND EXISTS (SELECT 1 FROM cancellations x WHERE x.session_id = c.session_id
                              AND x.student_id = c.student_id)
            """,
            penalties_params,
        )[0]
        credit_filters = dict(filters)
        if (credit_filters.get("method") or "").casefold() == "saldo a favor":
            credit_filters.pop("method")
        credit_where, credit_params = _filters(
            "p", None, end, date_column="cm.occurred_at", **credit_filters,
        )
        credit = self.db.one(
            f"""
            SELECT COALESCE(SUM(cm.amount_cents), 0) FROM credit_movements cm
            JOIN payments p ON p.id = cm.payment_id
            LEFT JOIN sessions s ON s.id = p.session_id
            WHERE {credit_where}
            """,
            credit_params,
        )[0]
        result = dict(cash) | dict(services)
        result["pending_cents"] = pending
        result["penalties_cents"] = penalties_total
        result["credit_cents"] = credit
        result["cash_flow_cents"] = (
            result["payment_received_cents"] - result["refunds_cents"] - result["expenses_cents"]
        )
        result["net_profit_cents"] = result["service_revenue_cents"] - result["expenses_cents"]
        return result


CHARGE_STATUS_LABELS = {
    "pending": "Pendiente",
    "partial": "Parcialmente pagado",
    "paid": "Pagado",
    "partially_refunded": "Reembolsado parcialmente",
    "refunded": "Reembolsado totalmente",
    "posted": "Registrado",
}
