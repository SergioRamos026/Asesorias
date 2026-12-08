"""Cotizaciones y versiones de tarifas. Los precios se guardan en centavos."""

from dataclasses import dataclass
from fractions import Fraction
from math import ceil

DURATIONS = (60, 90, 120, 150, 180)
DEFAULT_PRICES = (
    (100, 125, 150, 200, 250),
    (60, 75, 90, 120, 150),
    (50, 63, 75, 100, 125),
    (40, 50, 60, 80, 100),
    (35, 44, 53, 71, 88),
    (30, 38, 45, 60, 75),
)
OFFICIAL = {
    (tier, minutes): price * 100
    for tier, prices in enumerate(DEFAULT_PRICES, 1)
    for minutes, price in zip(DURATIONS, prices)
}


@dataclass(frozen=True)
class Quote:
    version_id: int
    participants: int
    minutes: int
    price_cents: int

    @property
    def total_cents(self):
        return self.participants * self.price_cents

    @property
    def hourly_cents(self):
        return round(Fraction(self.total_cents * 60, self.minutes))


def _label(tier):
    return "6 o más" if tier == 6 else str(tier)


def validate_tariff(prices):
    if set(prices) != set(OFFICIAL):
        raise ValueError("Completa las 30 tarifas de la tabla.")
    if any(type(price) is not int or price < 0 or price % 100 for price in prices.values()):
        raise ValueError("Las tarifas deben expresarse en pesos enteros no negativos.")
    issues = []
    for minutes in DURATIONS:
        for tier in range(1, 6):
            current = prices[tier, minutes]
            following = prices[tier + 1, minutes]
            if following > current:
                issues.append(f"{minutes} min: el precio por persona sube de {_label(tier)} a {_label(tier + 1)} participantes.")
            if (tier + 1) * following <= tier * current:
                issues.append(f"{minutes} min: el ingreso total no aumenta de {_label(tier)} a {_label(tier + 1)} participantes.")
        if prices[6, minutes] == 0:
            issues.append(f"{minutes} min: el ingreso total no aumenta al pasar de seis a siete participantes.")
    for tier in range(1, 7):
        for shorter, longer in zip(DURATIONS, DURATIONS[1:]):
            if prices[tier, longer] <= prices[tier, shorter]:
                issues.append(f"{_label(tier)} participantes: el precio no aumenta entre {shorter} y {longer} min.")
    return issues


class Rates:
    def __init__(self, db):
        self.db = db
        with db.transaction():
            if not db.one("SELECT 1 FROM rate_versions LIMIT 1"):
                self.save(OFFICIAL, "Tabla oficial inicial")

    def current_id(self):
        return self.db.one("SELECT MAX(id) FROM rate_versions")[0]

    def versions(self):
        return self.db.query("SELECT * FROM rate_versions ORDER BY id DESC")

    def tariff(self, version_id=None):
        version_id = self.current_id() if version_id is None else version_id
        rows = self.db.query("SELECT tier, minutes, price_cents FROM rates WHERE version_id = ?", (version_id,))
        if not rows:
            raise ValueError("No se encontró la versión de tarifas.")
        return {(row["tier"], row["minutes"]): row["price_cents"] for row in rows}

    def quote(self, participants, minutes, version_id=None):
        if type(participants) is not int or participants < 1:
            raise ValueError("Ingresa al menos un participante.")
        if type(minutes) is not int or not 60 <= minutes <= 180:
            raise ValueError("La duración debe estar entre 60 y 180 minutos.")
        version_id = self.current_id() if version_id is None else version_id
        prices = self.tariff(version_id)
        tier = min(participants, 6)
        if minutes in DURATIONS:
            cents = prices[tier, minutes]
        else:
            lower = minutes // 60 * 60
            increase = prices[tier, lower + 60] - prices[tier, lower]
            interpolated = Fraction(prices[tier, lower]) + Fraction(increase * (minutes - lower), 60)
            cents = ceil(interpolated / 100) * 100
        return Quote(version_id, participants, minutes, cents)

    def save(self, prices, description, *, accept_warnings=False):
        issues = validate_tariff(prices)
        if issues and not accept_warnings:
            raise ValueError("\n".join(issues))
        description = str(description).strip()
        if not description:
            raise ValueError("Escribe un nombre para la versión.")
        with self.db.transaction() as conn:
            version_id = self.db.execute(
                "INSERT INTO rate_versions(created_at, description) VALUES (?, ?)",
                (self.db.now().isoformat(timespec="seconds"), description),
            ).lastrowid
            conn.executemany(
                "INSERT INTO rates(version_id, tier, minutes, price_cents) VALUES (?, ?, ?, ?)",
                ((version_id, tier, minutes, price) for (tier, minutes), price in prices.items()),
            )
            self.db.audit("crear_tarifa", "rate_versions", version_id, {"avisos": issues})
        return version_id
