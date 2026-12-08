"""Acceso SQLite, configuración, migraciones y respaldos."""

from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
import json
import sqlite3
from uuid import uuid4

APP_ID = 0x41534553
MIGRATIONS = {
    1: ("base.sql", "operations.sql", "finance.sql", "academic.sql", "analytics.sql"),
}

DEFAULTS = {
    "system_name": "Asesorias",
    "teacher_name": "",
    "teacher_contact": "",
    "timezone": "America/Hermosillo",
    "reference_salary_cents": 31700,
    "reference_hours": 8,
    "cancellation_hours": 12,
    "max_group_size": 30,
    "available_hours": "",
    "payment_methods": ["Efectivo", "Transferencia bancaria", "Saldo a favor", "Otros"],
    "expense_categories": ["Transporte", "Material didáctico", "Impresiones", "Operación", "Otros"],
    "mastery_levels": ["No evaluado", "Insuficiente", "Básico", "En desarrollo", "Competente", "Dominado"],
    "appearance": "Claro",
    "backup_directory": "",
    "backup_frequency_hours": 0,
    "export_directory": "",
    "export_format": "PDF",
}


def _json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)


class Database:
    def __init__(self, path):
        self.path = Path(path).expanduser().resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        self.connection.row_factory = sqlite3.Row
        self._depth = 0
        try:
            self.execute("PRAGMA foreign_keys = ON")
            self._migrate()
            self.execute("PRAGMA journal_mode = WAL")
            self.execute("PRAGMA synchronous = FULL")
        except BaseException:
            self.connection.close()
            raise

    def close(self):
        self.connection.close()

    def execute(self, sql, params=()):
        return self.connection.execute(sql, params)

    def query(self, sql, params=()):
        return self.execute(sql, params).fetchall()

    def one(self, sql, params=()):
        return self.execute(sql, params).fetchone()

    @contextmanager
    def transaction(self):
        savepoint = f"transaction_{self._depth}"
        outer = self._depth == 0
        self.execute("BEGIN IMMEDIATE" if outer else f"SAVEPOINT {savepoint}")
        self._depth += 1
        try:
            yield self.connection
            self.execute("COMMIT" if outer else f"RELEASE SAVEPOINT {savepoint}")
        except BaseException:
            if self.connection.in_transaction:
                if outer:
                    self.execute("ROLLBACK")
                else:
                    self.execute(f"ROLLBACK TO SAVEPOINT {savepoint}")
                    self.execute(f"RELEASE SAVEPOINT {savepoint}")
            raise
        finally:
            self._depth -= 1

    def _migrate(self):
        identifier = self.one("PRAGMA application_id")[0]
        version = self.one("PRAGMA user_version")[0]
        has_tables = self.one("SELECT 1 FROM sqlite_master WHERE type='table' LIMIT 1")
        if identifier != APP_ID and (identifier or version or has_tables):
            raise ValueError("El archivo seleccionado no es una base de datos de Asesorias.")
        if version > max(MIGRATIONS):
            raise ValueError("La base de datos requiere una versión más reciente de Asesorias.")
        for revision in range(version + 1, max(MIGRATIONS) + 1):
            scripts = [(Path(__file__).parent / name).read_text(encoding="utf-8")
                       for name in MIGRATIONS[revision]]
            try:
                self.connection.executescript(
                    "BEGIN IMMEDIATE;\n" + "\n".join(scripts)
                    + f"\nPRAGMA application_id = {APP_ID};\nPRAGMA user_version = {revision};\nCOMMIT;"
                )
            except BaseException:
                if self.connection.in_transaction:
                    self.execute("ROLLBACK")
                raise

    def get_setting(self, key, default=None):
        row = self.one("SELECT value FROM settings WHERE key = ?", (key,))
        return json.loads(row["value"]) if row else DEFAULTS.get(key, default)

    def set_setting(self, key, value):
        self.execute(
            "INSERT INTO settings(key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, _json(value)),
        )

    def now(self):
        return datetime.now(ZoneInfo(self.get_setting("timezone"))).replace(tzinfo=None, microsecond=0)

    def audit(self, action, entity, entity_id=None, details=None):
        self.execute(
            "INSERT INTO audit_log(occurred_at, action, entity, entity_id, details) VALUES (?, ?, ?, ?, ?)",
            (self.now().isoformat(timespec="seconds"), action, entity, entity_id, _json(details)),
        )

    @staticmethod
    def _check(conn):
        checks = [row[0] for row in conn.execute("PRAGMA integrity_check")]
        if checks != ["ok"] or conn.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("La base de datos presenta errores de integridad.")

    def verify(self):
        self._check(self.connection)

    def backup(self, destination):
        target = Path(destination).expanduser().resolve()
        if target == self.path:
            raise ValueError("El respaldo debe guardarse en un archivo distinto de la base de datos.")
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_name(f".{target.name}.{uuid4().hex}.tmp")
        try:
            with closing(sqlite3.connect(temporary)) as backup:
                self.connection.backup(backup)
                self._check(backup)
            temporary.replace(target)
        finally:
            temporary.unlink(missing_ok=True)
        return target

    def restore(self, source):
        source = Path(source).expanduser().resolve()
        if source == self.path:
            raise ValueError("Selecciona un archivo de respaldo distinto de la base de datos activa.")
        if not source.is_file():
            raise ValueError("No se encontró el archivo de respaldo.")
        conn = sqlite3.connect(f"{source.as_uri()}?mode=ro", uri=True)
        try:
            identifier = conn.execute("PRAGMA application_id").fetchone()[0]
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            if identifier != APP_ID or not 1 <= version <= max(MIGRATIONS):
                raise ValueError("El respaldo no pertenece a una versión compatible de Asesorias.")
            self._check(conn)
            recovery = self.path.with_name(
                f"antes-de-restaurar-{datetime.now():%Y%m%d-%H%M%S-%f}.sqlite3"
            )
            self.backup(recovery)
            try:
                conn.backup(self.connection)
                self._migrate()
                self.verify()
            except BaseException:
                previous = sqlite3.connect(recovery)
                try:
                    previous.backup(self.connection)
                finally:
                    previous.close()
                raise
        finally:
            conn.close()
        return recovery
