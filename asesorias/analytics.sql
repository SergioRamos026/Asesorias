CREATE TABLE financial_goals (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL CHECK(length(trim(name)) > 0),
    kind TEXT NOT NULL CHECK(kind IN ('day', 'week', 'month', 'year', 'custom')),
    basis TEXT NOT NULL CHECK(basis IN ('gross', 'net')),
    amount_cents INTEGER NOT NULL CHECK(amount_cents > 0),
    start_date TEXT,
    end_date TEXT,
    active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0, 1)),
    created_at TEXT NOT NULL,
    CHECK(
        (kind = 'custom' AND start_date IS NOT NULL AND end_date IS NOT NULL AND end_date >= start_date)
        OR (kind != 'custom' AND start_date IS NULL AND end_date IS NULL)
    )
);
