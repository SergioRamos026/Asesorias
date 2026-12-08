CREATE TABLE settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE audit_log (
    id INTEGER PRIMARY KEY,
    occurred_at TEXT NOT NULL,
    action TEXT NOT NULL,
    entity TEXT NOT NULL,
    entity_id INTEGER,
    details TEXT NOT NULL
);
CREATE INDEX audit_by_entity ON audit_log(entity, entity_id, occurred_at);

CREATE TABLE rate_versions (
    id INTEGER PRIMARY KEY,
    created_at TEXT NOT NULL,
    description TEXT NOT NULL
);

CREATE TABLE rates (
    version_id INTEGER NOT NULL REFERENCES rate_versions(id),
    tier INTEGER NOT NULL CHECK (tier BETWEEN 1 AND 6),
    minutes INTEGER NOT NULL CHECK (minutes IN (60, 90, 120, 150, 180)),
    price_cents INTEGER NOT NULL CHECK (price_cents >= 0 AND price_cents % 100 = 0),
    PRIMARY KEY(version_id, tier, minutes)
);
