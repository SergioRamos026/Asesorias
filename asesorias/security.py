"""Control de acceso local y programación de respaldos."""

from datetime import datetime, timedelta
from hashlib import scrypt
from hmac import compare_digest
from pathlib import Path
from secrets import token_bytes

CREDENTIAL_KEY = "admin_password"


def _digest(password, salt):
    return scrypt(password.encode("utf-8"), salt=salt, n=2**15, r=8, p=1, maxmem=64 * 1024**2).hex()


def verify_password(db, password):
    stored = db.get_setting(CREDENTIAL_KEY)
    return not stored or compare_digest(stored["hash"], _digest(password, bytes.fromhex(stored["salt"])))


def change_password(db, current, replacement):
    if not verify_password(db, current):
        raise ValueError("La contraseña actual es incorrecta.")
    if replacement and not 8 <= len(replacement) <= 256:
        raise ValueError("Escribe una contraseña de entre 8 y 256 caracteres.")
    salt = token_bytes(16)
    record = {"algorithm": "scrypt", "salt": salt.hex(), "hash": _digest(replacement, salt)} if replacement else None
    with db.transaction():
        db.set_setting(CREDENTIAL_KEY, record)
        db.audit("cambiar_contrasena", "settings", details={"habilitada": bool(record)})


def automatic_backup(db):
    frequency = db.get_setting("backup_frequency_hours")
    if not frequency:
        return None
    now = db.now()
    previous = db.get_setting("last_automatic_backup")
    if previous and now - datetime.fromisoformat(previous) < timedelta(hours=frequency):
        return None
    directory = Path(db.get_setting("backup_directory") or db.path.parent / "respaldos")
    target = db.backup(directory / f"Asesorias-{now:%Y%m%d-%H%M%S}.sqlite3")
    db.set_setting("last_automatic_backup", now.isoformat())
    return target
