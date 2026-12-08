"""Financial comparisons, historical indicators, and hypothetical scenarios."""

from calendar import monthrange
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation, ROUND_CEILING, ROUND_HALF_UP

import numpy as np

from .rates import DURATIONS


def _amount(value):
    return int(Decimal(value).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def _dates(start, end):
    try:
        start = start if type(start) is date else date.fromisoformat(str(start))
        end = end if type(end) is date else date.fromisoformat(str(end))
    except ValueError as error:
        raise ValueError("Escribe fechas válidas para el periodo.") from error
    if end < start:
        raise ValueError("La fecha final debe ser igual o posterior a la inicial.")
    return start, end


def _period(reference, kind):
    if kind == "day":
        return reference, reference
    if kind == "week":
        start = reference - timedelta(days=reference.weekday())
        return start, start + timedelta(days=6)
    if kind == "month":
        last_day = monthrange(reference.year, reference.month)[1]
        return reference.replace(day=1), reference.replace(day=last_day)
    if kind == "year":
        return reference.replace(month=1, day=1), reference.replace(month=12, day=31)
    raise ValueError("El periodo debe ser diario, semanal, mensual o anual.")


@dataclass(frozen=True)
class SalaryComparison:
    hourly_cents: Decimal
    reference_hourly_cents: Decimal
    difference_cents: Decimal
    increase_percent: Decimal
    multiplier: Decimal
    hours_to_match: Decimal | None
    hours_saved: Decimal | None
    weekly_cents: int
    monthly_cents: int


@dataclass(frozen=True)
class QuoteEstimate:
    participants: int
    minutes: int
    sessions: int
    frequency: int
    weeks: int
    price_cents: int
    price_before_discount_cents: int
    discount_percent: Decimal
    session_cents: int
    total_cents: int
    hourly_cents: Decimal
    weekly_cents: int
    monthly_cents: int
    planned_period_cents: int
    expenses_cents: int
    net_cents: int
    goal_hours: Decimal | None
    goal_sessions: int | None
    gross_comparison: SalaryComparison
    net_comparison: SalaryComparison


@dataclass(frozen=True)
class Scenario:
    participants: int
    minutes: int
    total_cents: int


@dataclass(frozen=True)
class Projection:
    target_cents: int
    total_cents: int
    elapsed_minutes: int
    teaching_minutes: int
    seats: int
    reached: bool
    sessions: tuple[Scenario, ...]


@dataclass(frozen=True, slots=True)
class _ProjectionStep:
    minutes: int
    revenue: int
    seats: int
    previous: "_ProjectionStep | None"
    option: Scenario | None


def _largest_in_windows(values, width, count, missing):
    """Sliding maxima, with incomplete boundary windows padded to full width."""
    padded_size = len(values) + 2 * (width - 1)
    padded = np.full(padded_size + (-padded_size % width), missing, dtype=values.dtype)
    padded[width - 1:width - 1 + len(values)] = values
    blocks = padded.reshape(-1, width)
    left = np.maximum.accumulate(blocks, axis=1).ravel()
    right = np.maximum.accumulate(blocks[:, ::-1], axis=1)[:, ::-1].ravel()
    return np.maximum(right[:count], left[width - 1:width - 1 + count])


def _project_with_demand(target, available, capacity, limit, demand, preparation, rest, durations, tariff):
    """Optimize exact seat counts. Seats six and above have the same unit price."""
    income_bound = max(tariff.values()) * demand
    if income_bound >= 2**61:
        raise ValueError("Reduce la demanda para calcular la proyección con estas tarifas.")
    dtype = np.int32 if income_bound < 2**29 else np.int64
    missing = np.iinfo(dtype).min // 2
    positions = np.arange(demand + 1, dtype=dtype)
    history = [{0: np.array([0], dtype=dtype)}]
    best = (0, 0, 0, 0, 0)
    fastest = None
    for count in range(1, limit + 1):
        layer = {}
        overhead = count * preparation + (count - 1) * rest
        largest_seat = min(demand, count * capacity)
        for prior_duration, prior_scores in history[-1].items():
            for minutes in durations:
                teaching = prior_duration + minutes
                elapsed = teaching + overhead
                if elapsed > available or (fastest and elapsed > fastest[1]):
                    continue
                if teaching not in layer:
                    layer[teaching] = np.full(largest_seat + 1, missing, dtype=dtype)
                scores = layer[teaching]
                for seats in range(1, min(5, capacity, demand) + 1):
                    span = min(len(prior_scores), len(scores) - seats)
                    gain = seats * tariff[seats, minutes]
                    np.maximum(scores[seats:seats + span], prior_scores[:span] + gain, out=scores[seats:seats + span])
                if capacity >= 6 and largest_seat >= 6:
                    price = tariff[6, minutes]
                    width = min(capacity, demand) - 5
                    count_seats = min(largest_seat - 5, len(prior_scores) + width - 1)
                    values = prior_scores - positions[:len(prior_scores)] * price
                    gain = _largest_in_windows(values, width, count_seats, missing)
                    dest = scores[6:6 + count_seats]
                    np.maximum(dest, gain + positions[6:6 + count_seats] * price, out=dest)
        if not layer:
            break
        for teaching, scores in layer.items():
            seats = int(scores.argmax())
            revenue = int(scores[seats])
            elapsed = teaching + overhead
            candidate = (revenue, elapsed, seats, count, teaching)
            if (-revenue, elapsed, seats) < (-best[0], best[1], best[2]):
                best = candidate
            if revenue >= target:
                if fastest is None or (elapsed, -revenue, seats) < (fastest[1], -fastest[0], fastest[2]):
                    fastest = candidate
        history.append(layer)
    revenue, elapsed, seats, count, teaching = fastest or best
    path = []
    remaining_seats, remaining_money, remaining_minutes = seats, revenue, teaching
    while count > 0:
        found = False
        for minutes in durations:
            preceding = history[count - 1].get(remaining_minutes - minutes)
            if preceding is None:
                continue
            for size in range(1, min(capacity, remaining_seats) + 1):
                prior_size = remaining_seats - size
                amount = size * tariff[min(size, 6), minutes]
                if prior_size < len(preceding) and int(preceding[prior_size]) + amount == remaining_money:
                    path.append(Scenario(size, minutes, amount))
                    remaining_seats -= size
                    remaining_money -= amount
                    remaining_minutes -= minutes
                    found = True
                    break
            if found:
                break
        if not found:
            raise RuntimeError("No fue posible reconstruir la simulación.")
        count -= 1
    return Projection(target, revenue, elapsed, teaching, seats, fastest is not None, tuple(reversed(path)))


class Analytics:
    def __init__(self, db, rates, finance):
        self.db = db
        self.rates = rates
        self.finance = finance

    def today(self):
        value = self.db.now()
        return datetime.fromisoformat(str(value)).date()

    def compare_salary(self, hourly_cents, weekly_minutes=None):
        current = Decimal(hourly_cents)
        salary = Decimal(self.db.get_setting("reference_salary_cents", 31700))
        hours = Decimal(str(self.db.get_setting("reference_hours", 8)))
        if salary <= 0 or hours <= 0:
            raise ValueError("El salario diario y la jornada de referencia deben ser mayores a cero.")
        reference = salary / hours
        multiplier = current / reference
        hours_to_match = salary / current if current > 0 else None
        weekly_hours = hours * 5 if weekly_minutes is None else Decimal(weekly_minutes) / 60
        return SalaryComparison(
            current, reference, current - reference, (multiplier - 1) * 100,
            multiplier, hours_to_match, hours - hours_to_match if hours_to_match else None,
            _amount(current * weekly_hours), _amount(current * weekly_hours * 52 / 12),
        )

    def estimate(
        self, participants, minutes, sessions, frequency, weeks, expenses_cents,
        discount_percent=0, goal_cents=0,
    ):
        if sessions < 1 or frequency < 1 or weeks < 1:
            raise ValueError("Indica al menos una sesión, una sesión semanal y una semana.")
        if expenses_cents < 0 or goal_cents < 0:
            raise ValueError("Los gastos y la meta no pueden ser negativos.")
        try:
            discount = Decimal(str(discount_percent))
        except InvalidOperation as error:
            raise ValueError("El descuento debe ser un porcentaje válido.") from error
        if not discount.is_finite() or not 0 <= discount <= 100:
            raise ValueError("El descuento debe estar entre 0 y 100 %.")
        quote = self.rates.quote(participants, minutes)
        price = _amount(quote.price_cents * (100 - discount) / 100)
        session_total = price * participants
        total = session_total * sessions
        hourly = Decimal(session_total * 60) / minutes
        weekly = session_total * frequency
        net = total - expenses_cents
        net_hourly = Decimal(net * 60) / (minutes * sessions)
        goal_hours = Decimal(goal_cents) / hourly if goal_cents and hourly else None
        goal_sessions = (
            int((Decimal(goal_cents) / session_total).to_integral_value(rounding=ROUND_CEILING))
            if goal_cents and session_total else None
        )
        return QuoteEstimate(
            participants, minutes, sessions, frequency, weeks, price, quote.price_cents,
            discount, session_total, total, hourly, weekly, _amount(Decimal(weekly) * 52 / 12),
            weekly * weeks, expenses_cents, net, goal_hours, goal_sessions,
            self.compare_salary(hourly, frequency * minutes),
            self.compare_salary(net_hourly, frequency * minutes),
        )

    def alternatives(self, estimate):
        same_size = "1 participante" if estimate.participants == 1 else f"{estimate.participants} participantes"
        for duration in DURATIONS:
            quote = self.rates.quote(estimate.participants, duration)
            price = _amount(quote.price_cents * (100 - estimate.discount_percent) / 100)
            total = price * estimate.participants
            yield (same_size, duration, price, total, total - estimate.session_cents)
        for participants in range(1, min(7, int(self.db.get_setting("max_group_size", 20)) + 1)):
            if participants == estimate.participants:
                continue
            quote = self.rates.quote(participants, estimate.minutes)
            price = _amount(quote.price_cents * (100 - estimate.discount_percent) / 100)
            total = price * participants
            size = "1 participante" if participants == 1 else f"{participants} participantes"
            yield (size, estimate.minutes, price, total, total - estimate.session_cents)

    def optimize(
        self, target_cents, max_participants, available_minutes, max_sessions, demand=None,
        preparation_minutes=0, rest_minutes=0, durations=DURATIONS,
    ):
        """Find the shortest feasible combination, including preparation and breaks."""
        if target_cents <= 0:
            raise ValueError("La meta de la simulación debe ser mayor a cero.")
        if max_participants < 1 or max_sessions < 1 or available_minutes < 1:
            raise ValueError("Indica capacidad, sesiones y tiempo disponibles mayores a cero.")
        if preparation_minutes < 0 or rest_minutes < 0 or (demand is not None and demand < 0):
            raise ValueError("La demanda, la preparación y el descanso no pueden ser negativos.")
        durations = sorted(set(durations))
        if not durations or any(minutes not in DURATIONS for minutes in durations):
            raise ValueError("Selecciona al menos una duración ordinaria válida.")
        max_sessions = min(
            max_sessions,
            (available_minutes + rest_minutes) // (durations[0] + preparation_minutes + rest_minutes),
        )
        if demand is not None:
            max_sessions = min(max_sessions, demand)
        limited = demand is not None and demand < max_participants * max_sessions
        tariff = self.rates.tariff()
        if limited:
            return _project_with_demand(
                target_cents, available_minutes, max_participants, max_sessions, demand,
                preparation_minutes, rest_minutes, durations, tariff,
            )
        options = []
        for minutes in durations:
            seats, revenue = max(
                ((seats, seats * tariff[min(seats, 6), minutes]) for seats in range(1, max_participants + 1)),
                key=lambda choice: (choice[1], -choice[0]),
            )
            options.append(Scenario(seats, minutes, revenue))
        initial = _ProjectionStep(0, 0, 0, None, None)
        states = [initial]
        highest = initial
        fastest = None
        for session_index in range(max_sessions):
            following = {}
            overhead = preparation_minutes + (rest_minutes if session_index else 0)
            for state in states:
                for option in options:
                    elapsed = state.minutes + option.minutes + overhead
                    seats = state.seats + option.participants
                    if elapsed > available_minutes or (fastest and elapsed > fastest.minutes):
                        continue
                    revenue = state.revenue + option.total_cents
                    rank = (elapsed, -revenue, seats)
                    if revenue >= target_cents:
                        if fastest is None or rank < (fastest.minutes, -fastest.revenue, fastest.seats):
                            fastest = _ProjectionStep(elapsed, revenue, seats, state, option)
                        continue
                    if (-revenue, elapsed, seats) < (-highest.revenue, highest.minutes, highest.seats):
                        highest = _ProjectionStep(elapsed, revenue, seats, state, option)
                    if fastest and elapsed + durations[0] + preparation_minutes + rest_minutes > fastest.minutes:
                        continue
                    prior = following.get(elapsed)
                    if prior is None or (revenue, -seats) > (prior.revenue, -prior.seats):
                        following[elapsed] = _ProjectionStep(elapsed, revenue, seats, state, option)
            states = list(following.values())
            if not states:
                break
        selected = fastest or highest
        node = selected
        plan = []
        while node.option is not None:
            plan.append(node.option)
            node = node.previous
        plan.reverse()
        return Projection(
            target_cents, selected.revenue, selected.minutes, sum(row.minutes for row in plan),
            selected.seats, fastest is not None, tuple(plan),
        )

    def keep_goal(
        self, name, kind, amount_cents, basis="net", start_date=None, end_date=None, goal_id=None,
    ):
        name = name.strip()
        if not name or amount_cents <= 0:
            raise ValueError("Indica un nombre y un importe mayor a cero para la meta.")
        if kind not in ("day", "week", "month", "year", "custom") or basis not in ("gross", "net"):
            raise ValueError("Selecciona un periodo y una base de cálculo válidos.")
        if kind == "custom":
            start_date, end_date = (d.isoformat() for d in _dates(start_date, end_date))
        else:
            start_date, end_date = None, None
        values = (name, kind, basis, amount_cents, start_date, end_date)
        with self.db.transaction():
            if goal_id is None:
                result = self.db.execute(
                    """INSERT INTO financial_goals
                       (name, kind, basis, amount_cents, start_date, end_date, created_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    values + (self.db.now().isoformat(timespec="seconds"),),
                )
                goal_id = result.lastrowid
            else:
                result = self.db.execute(
                    """UPDATE financial_goals
                       SET name=?, kind=?, basis=?, amount_cents=?, start_date=?, end_date=?
                       WHERE id=?""",
                    values + (goal_id,),
                )
                if result.rowcount != 1:
                    raise ValueError("La meta seleccionada ya no existe.")
            self.db.audit("guardar_meta", "financial_goals", goal_id, {"amount_cents": amount_cents, "basis": basis})
        return goal_id

    def set_goal_active(self, goal_id, active):
        with self.db.transaction():
            self.db.execute("UPDATE financial_goals SET active=? WHERE id=?", (int(active), goal_id))
            self.db.audit("reactivar_meta" if active else "archivar_meta", "financial_goals", goal_id)

    def goals(self, as_of=None, include_archived=False, participants=4, minutes=120):
        as_of = as_of or self.today()
        goal_rows = self.db.query(
            "SELECT * FROM financial_goals WHERE active=1 OR ? ORDER BY active DESC, name",
            (int(include_archived),),
        )
        if not goal_rows:
            return []
        participants = min(participants, int(self.db.get_setting("max_group_size", 20)))
        quote = self.rates.quote(participants, minutes)
        results = []
        summaries = {}
        for row in goal_rows:
            goal = dict(row)
            if row["kind"] == "custom":
                start, end = _dates(row["start_date"], row["end_date"])
            else:
                start, end = _period(as_of, row["kind"])
            key = (start, end)
            if key not in summaries:
                summaries[key] = self.finance.summary(start, end)
            summary = summaries[key]
            field = "net_profit_cents" if row["basis"] == "net" else "gross_service_revenue_cents"
            result = summary.get(field, summary["service_revenue_cents"])
            missing = max(0, row["amount_cents"] - result)
            suggestions = (
                int((Decimal(missing) / quote.total_cents).to_integral_value(rounding=ROUND_CEILING))
                if quote.total_cents else None
            )
            goal.update(
                start=start, end=end, actual_cents=result, missing_cents=missing,
                percent=Decimal(result * 100) / row["amount_cents"], estimated_sessions=suggestions,
                estimated_hours=Decimal(missing * minutes) / (quote.total_cents * 60) if quote.total_cents else None,
                estimated_seats=suggestions * participants if suggestions is not None else None,
            )
            results.append(goal)
        return results

    def _sessions(self, start, end, *, delivered=False):
        date_column = "COALESCE(s.actual_end_at, s.ends_at)" if delivered else "s.starts_at"
        return self.db.query(
            f"""SELECT s.*,
                      COALESCE((SELECT SUM(c.amount_cents) FROM charges c
                                WHERE c.session_id=s.id AND NOT EXISTS (
                                    SELECT 1 FROM cancellations x
                                    WHERE x.session_id=c.session_id AND x.student_id=c.student_id
                                )), 0) AS service_cents,
                      COALESCE((SELECT SUM(e.amount_cents) FROM expenses e WHERE e.session_id=s.id), 0)
                          AS linked_expenses_cents
               FROM sessions s
               WHERE {date_column} >= ? AND {date_column} <= ?
               ORDER BY s.starts_at, s.id""",
            (start.isoformat(), f"{end.isoformat()}T23:59:59"),
        )

    @staticmethod
    def _minutes(session):
        if session["actual_start_at"] and session["actual_end_at"]:
            start = datetime.fromisoformat(session["actual_start_at"])
            end = datetime.fromisoformat(session["actual_end_at"])
            return max(0, (end - start).total_seconds() / 60)
        return session["duration_minutes"] + session["extended_minutes"]

    def dashboard(self, start, end):
        start, end = _dates(start, end)
        today = self.today()
        summary = self.finance.summary(start, end)
        daily = self.finance.summary(today, today)
        minutes = sum(
            self._minutes(row)
            for row in self._sessions(start, end, delivered=True)
            if row["status"] == "completed"
        )
        hours = Decimal(str(minutes)) / 60
        gross = summary.get("gross_service_revenue_cents", summary["service_revenue_cents"])
        hourly = Decimal(gross) / hours if hours else Decimal(0)
        upcoming = self.db.query(
            """SELECT s.id, s.starts_at, s.status, s.participant_count, s.modality,
                      s.agreed_price_cents, g.name AS group_name
               FROM sessions s LEFT JOIN groups g ON g.id=s.group_id
               WHERE s.starts_at >= ? AND s.status IN ('pending','confirmed')
               ORDER BY s.starts_at LIMIT 15""",
            (self.db.now().isoformat(timespec="seconds"),),
        )
        cancellations = self.db.query(
            """SELECT x.occurred_at, x.is_no_show, x.decision, s.starts_at, a.name AS student
               FROM cancellations x
               JOIN sessions s ON s.id=x.session_id JOIN students a ON a.id=x.student_id
               WHERE x.occurred_at BETWEEN ? AND ? ORDER BY x.occurred_at DESC LIMIT 15""",
            (start.isoformat(), f"{end.isoformat()}T23:59:59"),
        )
        attended_today = self.db.one(
            """SELECT COUNT(DISTINCT p.student_id) AS n
               FROM session_participants p JOIN sessions s ON s.id=p.session_id
               WHERE p.attendance IN ('present','late') AND substr(s.starts_at,1,10)=?""",
            (today.isoformat(),),
        )["n"]
        return {
            "summary": summary,
            "daily": daily,
            "weekly": self.finance.summary(*_period(today, "week")),
            "monthly": self.finance.summary(*_period(today, "month")),
            "yearly": self.finance.summary(*_period(today, "year")),
            "upcoming": upcoming,
            "cancellations": cancellations,
            "active_students": self.db.one("SELECT COUNT(*) AS n FROM students WHERE active=1")["n"],
            "attended_today": attended_today,
            "hours": hours,
            "hourly": hourly,
            "pending_sessions": self.db.one("SELECT COUNT(*) AS n FROM sessions WHERE status='pending'")["n"],
            "comparison": self.compare_salary(hourly),
            "goals": self.goals(as_of=end),
        }

    def history(self, start, end, frequency="week"):
        start, end = _dates(start, end)
        sessions = self._sessions(start, end)
        completed = [row for row in self._sessions(start, end, delivered=True) if row["status"] == "completed"]
        durations_by_date = defaultdict(float)
        for row in completed:
            delivered_at = row["actual_end_at"] or row["ends_at"]
            durations_by_date[date.fromisoformat(delivered_at[:10])] += self._minutes(row)
        current = start
        buckets = []
        while current <= end:
            _, bucket_last = _period(current, frequency)
            last = min(end, bucket_last)
            summary = self.finance.summary(current, last)
            minutes = sum(
                minutes for taught_on, minutes in durations_by_date.items() if current <= taught_on <= last
            )
            gross = summary.get("gross_service_revenue_cents", summary["service_revenue_cents"])
            summary["hourly_cents"] = Decimal(gross * 60) / Decimal(str(minutes)) if minutes else Decimal(0)
            buckets.append((current, last, summary))
            if last == end:
                break
            current = last + timedelta(days=1)
        groups = {"modality": {}, "size": {}, "duration": {}}
        hours = defaultdict(int)
        for row in sessions:
            if row["status"] not in ("cancelled", "rescheduled"):
                hours[datetime.fromisoformat(row["starts_at"]).hour] += 1
        for row in completed:
            for key, category in (
                ("modality", row["modality"] or "Sin modalidad"),
                ("size", row["participant_count"]),
                ("duration", row["duration_minutes"] + row["extended_minutes"]),
            ):
                values = groups[key].setdefault(category, [0, 0, 0, 0])
                values[0] += 1
                values[1] += row["service_cents"]
                values[2] += self._minutes(row)
                values[3] += row["linked_expenses_cents"]
        args = (start.isoformat(), end.isoformat())
        topics = self.db.query(
            """SELECT t.name, COUNT(*) AS n FROM session_topics st
               JOIN topics t ON t.id = st.topic_id JOIN sessions s ON s.id = st.session_id
               WHERE substr(s.starts_at,1,10) BETWEEN ? AND ?
                     AND s.status NOT IN ('cancelled','rescheduled')
               GROUP BY t.id ORDER BY n DESC, t.name""",
            args,
        )
        attendance = self.db.query(
            """SELECT p.attendance, COUNT(*) AS n, COUNT(DISTINCT p.student_id) AS students
               FROM session_participants p JOIN sessions s ON s.id=p.session_id
               WHERE substr(s.starts_at,1,10) BETWEEN ? AND ?
               GROUP BY p.attendance ORDER BY n DESC""",
            args,
        )
        academic = self.db.query(
            """SELECT a.recorded_on, t.name AS topic, COUNT(*) AS n, AVG(a.level_index) AS average_level
               FROM academic_progress a JOIN topics t ON t.id=a.topic_id
               WHERE a.recorded_on BETWEEN ? AND ?
               GROUP BY a.recorded_on, t.id ORDER BY a.recorded_on, t.name""",
            args,
        )
        attended_students = self.db.one(
            """SELECT COUNT(DISTINCT p.student_id) AS n
               FROM session_participants p JOIN sessions s ON s.id=p.session_id
               WHERE substr(s.starts_at,1,10) BETWEEN ? AND ?
               AND p.attendance IN ('present','late')""",
            args,
        )["n"]
        no_shows = self.db.one(
            """SELECT COUNT(*) AS n FROM cancellations
               WHERE is_no_show=1 AND occurred_at BETWEEN ? AND ?""",
            (start.isoformat(), f"{end.isoformat()}T23:59:59"),
        )["n"]
        summary = self.finance.summary(start, end)
        minutes = sum(self._minutes(row) for row in completed)
        units = Decimal(str(minutes)) / 60
        gross = summary.get("gross_service_revenue_cents", summary["service_revenue_cents"])
        return {
            "buckets": buckets, "summary": summary, "groups": groups, "hours": sorted(hours.items()),
            "topics": topics, "attendance": attendance, "academic": academic,
            "students": attended_students, "minutes": minutes,
            "completed": len(completed),
            "cancelled": sum(row["status"] == "cancelled" for row in sessions),
            "no_show": no_shows,
            "gross_comparison": self.compare_salary(Decimal(gross) / units if units else 0),
            "net_comparison": self.compare_salary(Decimal(summary["net_profit_cents"]) / units if units else 0),
            "goals": self.goals(as_of=end),
        }
