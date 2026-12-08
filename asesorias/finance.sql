CREATE TABLE charges (
    id INTEGER PRIMARY KEY,
    session_id INTEGER NOT NULL REFERENCES sessions(id),
    student_id INTEGER NOT NULL REFERENCES students(id),
    amount_cents INTEGER NOT NULL CHECK (amount_cents >= 0),
    created_at TEXT NOT NULL,
    UNIQUE (session_id, student_id)
);

CREATE TABLE charge_adjustments (
    id INTEGER PRIMARY KEY,
    charge_id INTEGER NOT NULL REFERENCES charges(id),
    previous_cents INTEGER NOT NULL CHECK (previous_cents >= 0),
    new_cents INTEGER NOT NULL CHECK (new_cents >= 0),
    kind TEXT NOT NULL CHECK (kind IN ('reprice', 'manual', 'refund', 'credit', 'cancellation')),
    reason TEXT NOT NULL CHECK (length(trim(reason)) > 0),
    occurred_at TEXT NOT NULL,
    CHECK (previous_cents <> new_cents)
);

CREATE TABLE payments (
    id INTEGER PRIMARY KEY,
    student_id INTEGER NOT NULL REFERENCES students(id),
    session_id INTEGER REFERENCES sessions(id),
    amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
    initial_credit_cents INTEGER NOT NULL DEFAULT 0
        CHECK (initial_credit_cents BETWEEN 0 AND amount_cents),
    method TEXT NOT NULL CHECK (length(trim(method)) > 0),
    concept TEXT NOT NULL CHECK (length(trim(concept)) > 0),
    status TEXT NOT NULL DEFAULT 'posted' CHECK (status = 'posted'),
    notes TEXT NOT NULL DEFAULT '',
    occurred_at TEXT NOT NULL
);

CREATE TABLE payment_allocations (
    id INTEGER PRIMARY KEY,
    payment_id INTEGER NOT NULL REFERENCES payments(id),
    charge_id INTEGER NOT NULL REFERENCES charges(id),
    amount_cents INTEGER NOT NULL CHECK (amount_cents <> 0),
    kind TEXT NOT NULL CHECK (kind IN ('direct', 'credit', 'refund', 'release', 'transfer')),
    occurred_at TEXT NOT NULL
);

CREATE TRIGGER payment_allocation_student
BEFORE INSERT ON payment_allocations
WHEN (SELECT student_id FROM payments WHERE id = NEW.payment_id)
    <> (SELECT student_id FROM charges WHERE id = NEW.charge_id)
BEGIN
    SELECT RAISE(ABORT, 'El pago y el cargo pertenecen a alumnos distintos.');
END;

CREATE TABLE refunds (
    id INTEGER PRIMARY KEY,
    payment_id INTEGER NOT NULL REFERENCES payments(id),
    charge_id INTEGER REFERENCES charges(id),
    amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
    method TEXT NOT NULL CHECK (length(trim(method)) > 0),
    reason TEXT NOT NULL CHECK (length(trim(reason)) > 0),
    occurred_at TEXT NOT NULL
);

CREATE TRIGGER refund_student
BEFORE INSERT ON refunds
WHEN NEW.charge_id IS NOT NULL
 AND (SELECT student_id FROM payments WHERE id = NEW.payment_id)
    <> (SELECT student_id FROM charges WHERE id = NEW.charge_id)
BEGIN
    SELECT RAISE(ABORT, 'El reembolso y el cargo pertenecen a alumnos distintos.');
END;

CREATE TABLE credit_movements (
    id INTEGER PRIMARY KEY,
    payment_id INTEGER NOT NULL REFERENCES payments(id),
    charge_id INTEGER REFERENCES charges(id),
    amount_cents INTEGER NOT NULL CHECK (amount_cents <> 0),
    kind TEXT NOT NULL CHECK (kind IN ('credit_granted', 'credit_applied', 'credit_refunded')),
    reason TEXT NOT NULL CHECK (length(trim(reason)) > 0),
    occurred_at TEXT NOT NULL,
    CHECK ((kind = 'credit_granted' AND amount_cents > 0) OR
           (kind IN ('credit_applied', 'credit_refunded') AND amount_cents < 0))
);

CREATE TABLE expenses (
    id INTEGER PRIMARY KEY,
    category TEXT NOT NULL CHECK (length(trim(category)) > 0),
    concept TEXT NOT NULL CHECK (length(trim(concept)) > 0),
    amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
    occurred_at TEXT NOT NULL,
    notes TEXT NOT NULL DEFAULT '',
    session_id INTEGER REFERENCES sessions(id),
    student_id INTEGER REFERENCES students(id)
);

CREATE INDEX charges_student_idx ON charges(student_id);
CREATE INDEX charge_adjustments_charge_idx ON charge_adjustments(charge_id, occurred_at);
CREATE INDEX payments_student_date_idx ON payments(student_id, occurred_at);
CREATE INDEX payments_date_idx ON payments(occurred_at);
CREATE INDEX payments_session_idx ON payments(session_id);
CREATE INDEX allocations_payment_idx ON payment_allocations(payment_id, charge_id);
CREATE INDEX allocations_charge_idx ON payment_allocations(charge_id, payment_id);
CREATE INDEX refunds_date_idx ON refunds(occurred_at);
CREATE INDEX refunds_payment_idx ON refunds(payment_id);
CREATE INDEX refunds_charge_idx ON refunds(charge_id);
CREATE INDEX credit_movements_payment_idx ON credit_movements(payment_id, occurred_at);
CREATE INDEX expenses_date_idx ON expenses(occurred_at);

CREATE VIEW finance_credit_balances AS
SELECT p.id AS payment_id, p.student_id, p.occurred_at,
       COALESCE(SUM(cm.amount_cents), 0) AS credit_cents
FROM payments p
LEFT JOIN credit_movements cm ON cm.payment_id = p.id
GROUP BY p.id;

CREATE VIEW finance_charge_balances AS
WITH applied AS (
    SELECT charge_id, SUM(amount_cents) AS applied_cents
    FROM payment_allocations
    GROUP BY charge_id
), returned AS (
    SELECT charge_id, SUM(amount_cents) AS refunded_cents
    FROM refunds WHERE charge_id IS NOT NULL
    GROUP BY charge_id
)
SELECT c.*, COALESCE(applied.applied_cents, 0) AS applied_cents,
       COALESCE(returned.refunded_cents, 0) AS refunded_cents,
       c.amount_cents - COALESCE(applied.applied_cents, 0) AS pending_cents,
       CASE
           WHEN returned.refunded_cents > 0 AND COALESCE(applied.applied_cents, 0) = 0
               THEN 'refunded'
           WHEN returned.refunded_cents > 0 THEN 'partially_refunded'
           WHEN c.amount_cents = COALESCE(applied.applied_cents, 0) THEN 'paid'
           WHEN applied.applied_cents > 0 THEN 'partial'
           ELSE 'pending'
       END AS status
FROM charges c
LEFT JOIN applied ON applied.charge_id = c.id
LEFT JOIN returned ON returned.charge_id = c.id;

CREATE VIEW finance_journal AS
SELECT p.occurred_at, 'payment' AS kind, 'Pago recibido' AS type, p.amount_cents,
       p.concept, p.method, p.id AS reference_id, p.session_id, p.student_id, p.notes,
       p.initial_credit_cents
FROM payments p
UNION ALL
SELECT r.occurred_at, 'refund', 'Reembolso', -r.amount_cents, r.reason, r.method,
       r.id, COALESCE(c.session_id, p.session_id), p.student_id, '', 0
FROM refunds r JOIN payments p ON p.id = r.payment_id
LEFT JOIN charges c ON c.id = r.charge_id
UNION ALL
SELECT cm.occurred_at, cm.kind,
       CASE cm.kind WHEN 'credit_granted' THEN 'Saldo a favor generado'
                    WHEN 'credit_applied' THEN 'Saldo a favor aplicado'
                    ELSE 'Saldo a favor reembolsado' END,
       cm.amount_cents, cm.reason, 'Saldo a favor', cm.id,
       COALESCE(c.session_id, p.session_id), p.student_id, '', 0
FROM credit_movements cm JOIN payments p ON p.id = cm.payment_id
LEFT JOIN charges c ON c.id = cm.charge_id
UNION ALL
SELECT pa.occurred_at, 'payment_transferred', 'Pago aplicado a reprogramación',
       pa.amount_cents, p.concept, p.method, pa.id, c.session_id, c.student_id, '', 0
FROM payment_allocations pa JOIN payments p ON p.id = pa.payment_id
JOIN charges c ON c.id = pa.charge_id
WHERE pa.kind = 'transfer' AND pa.amount_cents > 0
UNION ALL
SELECT a.occurred_at, 'charge_adjusted', 'Ajuste de cargo',
       a.new_cents - a.previous_cents, a.reason, '', a.id,
       c.session_id, c.student_id, '', 0
FROM charge_adjustments a JOIN charges c ON c.id = a.charge_id
UNION ALL
SELECT e.occurred_at, 'expense', 'Gasto', -e.amount_cents, e.concept, '',
       e.id, e.session_id, e.student_id, e.notes, 0
FROM expenses e;
