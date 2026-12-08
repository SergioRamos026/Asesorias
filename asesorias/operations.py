"""Estudiantes, grupos, temas y ciclo de vida de las asesorías."""

import re
from datetime import date, datetime, time, timedelta
from unicodedata import normalize, combining
from zoneinfo import ZoneInfo

from .finance import Finance
from .rates import DURATIONS, Rates


SESSION_STATES = {
    "pending": "Pendiente de confirmación",
    "confirmed": "Confirmada",
    "in_progress": "En curso",
    "completed": "Finalizada",
    "cancelled": "Cancelada",
    "rescheduled": "Reprogramada",
    "no_show": "Inasistencia",
}
ATTENDANCE_STATES = {
    "pending": "Por registrar",
    "present": "Presente",
    "absent": "Ausente",
    "late": "Llegada tardía",
    "excused": "Ausencia justificada",
    "cancelled": "Canceló",
}
CANCELLATION_DECISIONS = {"full", "partial", "waive", "refund", "credit", "reschedule"}
PLANNED_STATES = {"pending", "confirmed"}
OPEN_STATES = PLANNED_STATES | {"in_progress"}


class ScheduleConflict(ValueError):
    """La reserva necesita autorización explícita para superponerse."""

    def __init__(self, session):
        self.session_id = session["id"]
        when = datetime.fromisoformat(session["starts_at"]).strftime("%d/%m/%Y a las %H:%M")
        super().__init__(f"El horario se superpone con la asesoría #{self.session_id} del {when}.")


def _search_key(value):
    return "".join(c for c in normalize("NFKD", str(value).casefold()) if not combining(c))


def _matches(row, search, fields):
    return _search_key(search.strip()) in _search_key(" ".join(str(row[field] or "") for field in fields))


def _selection(values):
    result = tuple(dict.fromkeys(int(value) for value in values))
    if any(value <= 0 for value in result):
        raise ValueError("Selecciona registros válidos.")
    return result


def _text(value):
    return "" if value is None else str(value).strip()


def _reason(value):
    result = _text(value)
    if not result:
        raise ValueError("Escribe el motivo de la operación.")
    return result


def _date_string(value):
    if isinstance(value, datetime):
        value = value.date()
    try:
        return value.isoformat() if isinstance(value, date) else date.fromisoformat(str(value)).isoformat()
    except ValueError as error:
        raise ValueError("La fecha indicada no es válida.") from error


class Operations:
    def __init__(self, db):
        self.db = db
        self.rates = Rates(db)
        self.finance = Finance(db)

    def _timestamp(self, value):
        try:
            if isinstance(value, datetime):
                moment = value
            elif isinstance(value, date):
                moment = datetime.combine(value, time.min)
            else:
                moment = datetime.fromisoformat(str(value))
        except ValueError as error:
            raise ValueError("La fecha o la hora indicada no es válida.") from error

        if moment.tzinfo is not None:
            zone = ZoneInfo(self.db.get_setting("timezone", "America/Hermosillo"))
            moment = moment.astimezone(zone).replace(tzinfo=None)
        return moment.isoformat(timespec="seconds")

    def _require(self, table, item_id, label):
        item = self.db.one(f"SELECT * FROM {table} WHERE id = ?", (item_id,))
        if item is None:
            raise ValueError(f"No se encontró {label} #{item_id}.")
        return item

    def _save(self, table, item_id, fields):
        if item_id is None:
            columns = ", ".join(fields)
            placeholders = ", ".join("?" for _ in fields)
            return self.db.execute(
                f"INSERT INTO {table} ({columns}) VALUES ({placeholders})", tuple(fields.values())
            ).lastrowid

        if fields:
            assignments = ", ".join(f"{field} = ?" for field in fields)
            self.db.execute(f"UPDATE {table} SET {assignments} WHERE id = ?", (*fields.values(), item_id))
        return item_id

    def _link(self, table, master_field, master_id, linked_field, selection):
        self.db.execute(f"DELETE FROM {table} WHERE {master_field} = ?", (master_id,))
        for item_id in selection:
            self.db.execute(
                f"INSERT INTO {table} ({master_field}, {linked_field}) VALUES (?, ?)",
                (master_id, item_id),
            )

    def _validate_selection(self, table, selection, label, existing=()):
        for item_id in selection:
            item = self._require(table, item_id, label)
            if "active" in item.keys() and not item["active"] and item_id not in existing:
                raise ValueError(f"El registro «{item['name']}» está archivado.")

    def get_student(self, student_id):
        return self._require("students", student_id, "el alumno")

    def list_students(self, search="", active=None):
        rows = self.db.query(
            "SELECT * FROM students WHERE (? IS NULL OR active = ?) ORDER BY name COLLATE NOCASE, id",
            (active, active),
        )
        fields = ("id", "name", "phone", "email", "institution", "grade", "school_group", "notes")
        return [row for row in rows if not search or _matches(row, search, fields)]

    def save_student(self, student_id=None, **fields):
        text_fields = ("name", "phone", "email", "institution", "grade", "school_group", "notes")
        values = {key: _text(fields[key]) for key in text_fields if key in fields}
        if student_id is None or "name" in values:
            if not values.get("name"):
                raise ValueError("Escribe el nombre completo del alumno.")
        if values.get("email") and not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", values["email"]):
            raise ValueError("El correo electrónico no es válido.")
        if "active" in fields:
            values["active"] = int(bool(fields["active"]))
        if "registered_on" in fields:
            values["registered_on"] = _date_string(fields["registered_on"])
        elif student_id is None:
            values["registered_on"] = self.db.now().date().isoformat()

        with self.db.transaction():
            if student_id is not None:
                self.get_student(student_id)
            item_id = self._save("students", student_id, values)
            self.db.audit("crear" if student_id is None else "editar", "students", item_id, values)
            return item_id

    def archive_student(self, student_id):
        return self.save_student(student_id, active=False)

    def get_group(self, group_id):
        return self._require("groups", group_id, "el grupo")

    def list_groups(self, search="", active=None):
        rows = self.db.query(
            """SELECT g.*, (SELECT COUNT(*) FROM group_members m WHERE m.group_id=g.id) AS member_count
               FROM groups g WHERE (? IS NULL OR active=?) ORDER BY name COLLATE NOCASE, id""",
            (active, active),
        )
        return [row for row in rows if not search or _matches(row, search, ("id", "name", "notes"))]

    def group_members(self, group_id):
        return self.db.query(
            """SELECT st.*, gm.student_id, gm.group_id FROM group_members gm
               JOIN students st ON st.id=gm.student_id WHERE gm.group_id=?
               ORDER BY st.name COLLATE NOCASE, st.id""",
            (group_id,),
        )

    def group_topics(self, group_id):
        return self.db.query(
            """SELECT t.*, gt.topic_id, gt.group_id FROM group_topics gt
               JOIN topics t ON t.id=gt.topic_id WHERE gt.group_id=? ORDER BY t.name COLLATE NOCASE, t.id""",
            (group_id,),
        )

    def save_group(self, group_id=None, *, student_ids=None, topic_ids=None, **fields):
        values = {key: _text(fields[key]) for key in ("name", "kind", "usual_schedule", "notes") if key in fields}
        if group_id is None or "name" in values:
            if not values.get("name"):
                raise ValueError("Escribe el nombre del grupo.")
        if "kind" in values and values["kind"] not in ("permanent", "temporary"):
            raise ValueError("Selecciona un tipo de grupo válido.")
        if "active" in fields:
            values["active"] = int(bool(fields["active"]))
        if "created_on" in fields:
            values["created_on"] = _date_string(fields["created_on"])
        elif group_id is None:
            values["created_on"] = self.db.now().date().isoformat()

        with self.db.transaction():
            if group_id is not None:
                self.get_group(group_id)
            item_id = self._save("groups", group_id, values)
            if student_ids is not None:
                student_ids = _selection(student_ids)
                existing = tuple(member["id"] for member in self.group_members(item_id))
                self._validate_selection("students", student_ids, "el alumno", existing)
                self._link("group_members", "group_id", item_id, "student_id", student_ids)
            if topic_ids is not None:
                topic_ids = _selection(topic_ids)
                existing = tuple(topic["id"] for topic in self.group_topics(item_id))
                self._validate_selection("topics", topic_ids, "el tema", existing)
                self._link("group_topics", "group_id", item_id, "topic_id", topic_ids)
            self.db.audit(
                "crear" if group_id is None else "editar", "groups", item_id,
                {**values, "student_ids": student_ids, "topic_ids": topic_ids},
            )
            return item_id

    def archive_group(self, group_id):
        return self.save_group(group_id, active=False)

    def get_topic(self, topic_id):
        return self._require("topics", topic_id, "el tema")

    def list_topics(self, active=None):
        return self.db.query(
            """SELECT t.*, p.name AS parent_name FROM topics t LEFT JOIN topics p ON p.id=t.parent_id
               WHERE (? IS NULL OR t.active=?) ORDER BY t.name COLLATE NOCASE, t.id""",
            (active, active),
        )

    def save_topic(self, topic_id=None, **fields):
        text_fields = ("name", "description", "difficulty", "prerequisites", "objectives", "material", "teacher_notes")
        values = {key: _text(fields[key]) for key in text_fields if key in fields}
        if topic_id is None or "name" in values:
            if not values.get("name"):
                raise ValueError("Escribe el nombre del tema.")
        if "active" in fields:
            values["active"] = int(bool(fields["active"]))

        with self.db.transaction():
            if topic_id is not None:
                self.get_topic(topic_id)
            if "parent_id" in fields:
                parent_id = fields["parent_id"]
                values["parent_id"] = parent_id
                visited = {topic_id}
                while parent_id is not None:
                    if parent_id in visited:
                        raise ValueError("El tema superior no puede ser el mismo tema ni uno de sus subtemas.")
                    visited.add(parent_id)
                    parent_id = self.get_topic(parent_id)["parent_id"]
            item_id = self._save("topics", topic_id, values)
            self.db.audit("crear" if topic_id is None else "editar", "topics", item_id, values)
            return item_id

    def archive_topic(self, topic_id):
        return self.save_topic(topic_id, active=False)

    def list_sessions(self, start=None, end=None, search="", status=None, student_id=None, group_id=None):
        clauses = []
        params = []
        if start is not None:
            clauses.append("s.starts_at >= ?")
            params.append(self._timestamp(start))
        if end is not None:
            if (
                isinstance(end, date) and not isinstance(end, datetime)
                or isinstance(end, str) and len(end) == 10
            ):
                end = datetime.combine(date.fromisoformat(_date_string(end)), time.max)
            clauses.append("s.starts_at <= ?")
            params.append(self._timestamp(end))
        if status is not None:
            clauses.append("s.status = ?")
            params.append(status)
        if group_id is not None:
            clauses.append("s.group_id = ?")
            params.append(group_id)

        student_columns = ""
        student_join = ""
        if student_id is not None:
            student_columns = """, sp.attendance, sp.arrival_at, sp.departure_at,
                                  sp.price_cents AS student_price_cents"""
            student_join = "JOIN session_participants sp ON sp.session_id=s.id AND sp.student_id=?"
            params.insert(0, student_id)
        where = "WHERE " + " AND ".join(clauses) if clauses else ""
        rows = self.db.query(
            f"""SELECT s.*, g.name AS group_name,
                strftime('%Y-%m-%dT%H:%M:%S', s.ends_at, '+' || s.extended_minutes || ' minutes') AS effective_ends_at,
                COALESCE((SELECT SUM(p.price_cents) FROM session_participants p WHERE p.session_id=s.id),0)
                    AS total_cents,
                (SELECT COUNT(*) FROM session_participants p WHERE p.session_id=s.id AND p.confirmed=1)
                    AS confirmed_count,
                (SELECT COUNT(*) FROM session_participants p WHERE p.session_id=s.id
                    AND p.attendance IN ('present','late')) AS present_count,
                (SELECT group_concat(st.name, ', ') FROM session_participants p JOIN students st ON st.id=p.student_id
                    WHERE p.session_id=s.id AND p.confirmed=1) AS participant_names,
                (SELECT group_concat(t.name, ', ') FROM session_topics st JOIN topics t ON t.id=st.topic_id
                    WHERE st.session_id=s.id) AS topic_names
                {student_columns}
                FROM sessions s {student_join} LEFT JOIN groups g ON g.id=s.group_id {where}
                ORDER BY s.starts_at, s.id""",
            params,
        )
        fields = ("id", "group_name", "location", "modality", "notes", "participant_names", "topic_names")
        return [row for row in rows if not search or _matches(row, search, fields)]

    def get_session(self, session_id):
        self._require("sessions", session_id, "la sesión")
        return self.db.one(
            """SELECT s.*, g.name AS group_name,
                      strftime('%Y-%m-%dT%H:%M:%S', s.ends_at, '+' || s.extended_minutes || ' minutes') AS effective_ends_at,
                      COALESCE((SELECT SUM(p.price_cents) FROM session_participants p WHERE p.session_id=s.id),0)
                          AS total_cents,
                      (SELECT COUNT(*) FROM session_participants p WHERE p.session_id=s.id AND p.confirmed=1)
                          AS confirmed_count
               FROM sessions s LEFT JOIN groups g ON g.id=s.group_id WHERE s.id=?""",
            (session_id,),
        )

    def participants(self, session_id):
        return self.db.query(
            """SELECT p.*, st.name FROM session_participants p JOIN students st ON st.id=p.student_id
               WHERE p.session_id=? ORDER BY st.name COLLATE NOCASE, st.id""",
            (session_id,),
        )

    def session_topics(self, session_id):
        return self.db.query(
            """SELECT t.*, st.topic_id, st.session_id FROM session_topics st
               JOIN topics t ON t.id=st.topic_id WHERE st.session_id=? ORDER BY t.name COLLATE NOCASE, t.id""",
            (session_id,),
        )

    def session_exercises(self, session_id):
        return self.db.query(
            """SELECT e.*, se.exercise_id, se.session_id FROM session_exercises se
               JOIN exercises e ON e.id=se.exercise_id WHERE se.session_id=? ORDER BY e.id""",
            (session_id,),
        )

    def _participant(self, session_id, student_id):
        result = self.db.one(
            "SELECT * FROM session_participants WHERE session_id=? AND student_id=?", (session_id, student_id)
        )
        if result is None:
            raise ValueError("El alumno no figura entre los participantes de la sesión.")
        return result

    def _validate_participant_count(self, selection):
        if not selection:
            raise ValueError("Selecciona al menos un participante confirmado.")
        limit = int(self.db.get_setting("max_group_size", 30))
        if len(selection) > limit:
            raise ValueError(f"Esta sesión supera la capacidad configurada de {limit} alumnos.")

    @staticmethod
    def _duration(value):
        if value not in DURATIONS:
            raise ValueError("Elige una duración entre 1 y 3 horas, en intervalos de 30 minutos.")
        return int(value)

    def _validate_conflict(self, starts_at, ends_at, excluded_id=None):
        start = starts_at.replace("T", " ")
        end = ends_at.replace("T", " ")
        clash = self.db.one(
            """SELECT id, starts_at FROM sessions
               WHERE status IN ('pending','confirmed','in_progress','completed')
                 AND (? IS NULL OR id<>?)
                 AND datetime(starts_at) < ?
                 AND datetime(ends_at, '+' || extended_minutes || ' minutes') > ?
               ORDER BY starts_at, id LIMIT 1""",
            (excluded_id, excluded_id, end, start),
        )
        if clash:
            raise ScheduleConflict(clash)

    def _reservation_prices(self, student_ids, duration_minutes, source_id):
        if source_id is None:
            quote = self.rates.quote(len(student_ids), duration_minutes)
            return quote, {student_id: (quote.price_cents, quote.price_cents) for student_id in student_ids}

        source = self.get_session(source_id)
        quote = self.rates.quote(source["tariff_participant_count"], duration_minutes, source["rate_version_id"])
        change = quote.price_cents - source["agreed_price_cents"]
        previous_prices = {
            row["student_id"]: (row["base_price_cents"], row["price_cents"])
            for row in self.participants(source_id) if row["confirmed"]
        }
        return quote, {
            student_id: (max(0, previous_prices[student_id][0] + change), max(0, previous_prices[student_id][1] + change))
            for student_id in student_ids
        }

    def create_session(
        self, *, starts_at, duration_minutes, student_ids, topic_ids=(), group_id=None, location="",
        modality="", payment_mode="", notes="", status="pending", allow_overlap=False, repeat_count=1,
        repeat_every_days=7, _replaced_session_id=None, _price_source_id=None,
    ):
        starts_at = datetime.fromisoformat(self._timestamp(starts_at))
        duration_minutes = self._duration(duration_minutes)
        student_ids, topic_ids = _selection(student_ids), _selection(topic_ids)
        if status not in PLANNED_STATES:
            raise ValueError("Una nueva asesoría debe quedar pendiente o confirmada.")
        if not isinstance(repeat_count, int) or not 1 <= repeat_count <= 366:
            raise ValueError("La reserva recurrente debe incluir de 1 a 366 sesiones.")
        if not isinstance(repeat_every_days, int) or not 1 <= repeat_every_days <= 366:
            raise ValueError("El intervalo de recurrencia debe ser de 1 a 366 días.")

        with self.db.transaction() as conn:
            self._validate_participant_count(student_ids)
            self._validate_selection("students", student_ids, "el alumno")
            self._validate_selection("topics", topic_ids, "el tema")
            if group_id is not None:
                self._validate_selection("groups", (group_id,), "el grupo")
            quote, prices = self._reservation_prices(student_ids, duration_minutes, _price_source_id)
            created = []
            for index in range(repeat_count):
                begin = starts_at + timedelta(days=index * repeat_every_days)
                end = begin + timedelta(minutes=duration_minutes)
                begin = self._timestamp(begin)
                end = self._timestamp(end)
                if not allow_overlap:
                    self._validate_conflict(begin, end, _replaced_session_id)
                session_id = self._save(
                    "sessions", None,
                    dict(
                        starts_at=begin, ends_at=end, duration_minutes=duration_minutes, group_id=group_id,
                        location=_text(location), modality=_text(modality), payment_mode=_text(payment_mode),
                        notes=_text(notes), status=status, rate_version_id=quote.version_id,
                        participant_count=len(student_ids), tariff_participant_count=quote.participants,
                        agreed_price_cents=quote.price_cents,
                    ),
                )
                for student_id, (base, amount) in prices.items():
                    self.db.execute(
                        """INSERT INTO session_participants (session_id,student_id,price_cents,base_price_cents)
                           VALUES (?,?,?,?)""",
                        (session_id, student_id, amount, base),
                    )
                self._link("session_topics", "session_id", session_id, "topic_id", topic_ids)
                self.finance.sync_session_charges(
                    conn, session_id, {student_id: amount for student_id, (_, amount) in prices.items()},
                    "Reserva de asesoría",
                )
                self.db.audit(
                    "reservar", "sessions", session_id,
                    {"starts_at": begin, "student_ids": student_ids, "overlap_authorized": bool(allow_overlap)},
                )
                created.append(session_id)
            return created

    def preview_reprice(self, session_id, student_ids, duration_minutes=None):
        session = self.get_session(session_id)
        if session["status"] not in PLANNED_STATES:
            raise ValueError("La tarifa acordada queda fija al iniciar la asesoría.")
        selection = _selection(student_ids)
        self._validate_participant_count(selection)
        historical = self.participants(session_id)
        self._validate_selection(
            "students", selection, "el alumno", tuple(row["student_id"] for row in historical if row["confirmed"])
        )
        resolved_ids = {row["student_id"] for row in self.db.query(
            "SELECT DISTINCT student_id FROM cancellations WHERE session_id=?", (session_id,)
        )}
        if resolved_ids.intersection(selection):
            raise ValueError("Para volver a incorporar un alumno con cancelación resuelta, crea otra reserva.")
        duration = session["duration_minutes"] if duration_minutes is None else self._duration(duration_minutes)
        quote = self.rates.quote(len(selection), duration, session["rate_version_id"])
        adjustments = {
            row["student_id"]: row["price_cents"] - row["base_price_cents"]
            for row in historical if row["confirmed"]
        }
        old_total = session["participant_count"] * session["agreed_price_cents"] + sum(adjustments.values())
        prices = {
            student_id: max(0, quote.price_cents + adjustments.get(student_id, 0))
            for student_id in selection
        }
        new_total = sum(prices.values())
        return {
            "old_count": session["participant_count"],
            "old_price_cents": session["agreed_price_cents"],
            "old_total_cents": old_total,
            "new_count": quote.participants,
            "new_price_cents": quote.price_cents,
            "new_total_cents": new_total,
            "difference_per_student_cents": quote.price_cents - session["agreed_price_cents"],
            "difference_total_cents": new_total - old_total,
            "rate_version_id": quote.version_id,
            "participant_prices": prices,
        }

    def _apply_reprice(self, conn, session_id, selection, preview, reason):
        price = preview["new_price_cents"]
        prices = {}
        for participant in self.participants(session_id):
            student_id = participant["student_id"]
            if student_id not in selection and participant["confirmed"]:
                self.db.execute(
                    """UPDATE session_participants
                       SET confirmed=0, attendance='cancelled', price_cents=0
                       WHERE session_id=? AND student_id=?""",
                    (session_id, student_id),
                )
                prices[student_id] = 0
            elif student_id not in selection:
                prices[student_id] = participant["price_cents"]

        for student_id in selection:
            adjusted_price = preview["participant_prices"][student_id]
            self.db.execute(
                """INSERT INTO session_participants (session_id,student_id,price_cents,base_price_cents)
                   VALUES (?,?,?,?) ON CONFLICT(session_id,student_id) DO UPDATE SET
                     price_cents=excluded.price_cents, base_price_cents=excluded.base_price_cents,
                     attendance=CASE WHEN session_participants.confirmed=0 THEN 'pending'
                                     ELSE session_participants.attendance END, confirmed=1""",
                (session_id, student_id, adjusted_price, price),
            )
            prices[student_id] = adjusted_price
        self.finance.sync_session_charges(conn, session_id, prices, reason)
        self.db.execute(
            "UPDATE sessions SET participant_count=?, tariff_participant_count=?, agreed_price_cents=? WHERE id=?",
            (len(selection), len(selection), price, session_id),
        )
        self.db.audit(
            "recotizar", "sessions", session_id,
            {**preview, "student_ids": selection, "reason": reason},
        )

    def reprice(self, session_id, student_ids, reason="Cambio de participantes autorizado"):
        selection = _selection(student_ids)
        reason = _reason(reason)
        with self.db.transaction() as conn:
            preview = self.preview_reprice(session_id, selection)
            self._apply_reprice(conn, session_id, selection, preview, reason)
            return preview

    def _update_topics(self, session_id, topic_ids):
        selected = _selection(topic_ids)
        existing = tuple(row["id"] for row in self.session_topics(session_id))
        self._validate_selection("topics", selected, "el tema", existing)
        self._link("session_topics", "session_id", session_id, "topic_id", selected)

    def update_session(
        self, session_id, *, starts_at=None, duration_minutes=None, topic_ids=None, group_id=...,
        location=None, modality=None, payment_mode=None, notes=None, allow_overlap=False,
    ):
        with self.db.transaction() as conn:
            session = self.get_session(session_id)
            fields = {
                key: _text(value)
                for key, value in {
                    "location": location, "modality": modality, "payment_mode": payment_mode, "notes": notes,
                }.items()
                if value is not None
            }
            start = self._timestamp(starts_at) if starts_at is not None else session["starts_at"]
            duration = self._duration(duration_minutes) if duration_minutes is not None else session["duration_minutes"]
            schedule_changed = start != session["starts_at"] or duration != session["duration_minutes"]
            group_changed = group_id is not ... and group_id != session["group_id"]
            if session["status"] not in OPEN_STATES | {"completed"}:
                raise ValueError("Consulta el historial para ver los datos de esta sesión cerrada.")
            if session["status"] not in PLANNED_STATES and (schedule_changed or group_changed):
                raise ValueError("El horario y el grupo quedan fijos al iniciar la asesoría.")
            if group_changed:
                if group_id is not None:
                    self._validate_selection("groups", (group_id,), "el grupo")
                fields["group_id"] = group_id
            if schedule_changed:
                end = self._timestamp(datetime.fromisoformat(start) + timedelta(minutes=duration))
                if not allow_overlap:
                    self._validate_conflict(start, end, session_id)
                if duration != session["duration_minutes"]:
                    selection = tuple(row["student_id"] for row in self.participants(session_id) if row["confirmed"])
                    preview = self.preview_reprice(session_id, selection, duration)
                    self._apply_reprice(conn, session_id, selection, preview, "Cambio de duración autorizado")
                fields |= {"starts_at": start, "ends_at": end, "duration_minutes": duration}
            if topic_ids is not None:
                self._update_topics(session_id, topic_ids)
            self._save("sessions", session_id, fields)
            self.db.audit(
                "editar", "sessions", session_id,
                {**fields, "topic_ids": None if topic_ids is None else list(self.session_topics_ids(session_id)),
                 "overlap_authorized": bool(allow_overlap)},
            )
            return session_id

    def session_topics_ids(self, session_id):
        return tuple(row["id"] for row in self.session_topics(session_id))

    def confirm_session(self, session_id):
        with self.db.transaction():
            session = self.get_session(session_id)
            if session["status"] == "confirmed":
                return session_id
            if session["status"] != "pending":
                raise ValueError("Solo se puede confirmar una asesoría pendiente.")
            self._save("sessions", session_id, {"status": "confirmed"})
            self.db.audit("confirmar", "sessions", session_id)
            return session_id

    def start_session(self, session_id, actual_start_at=None):
        stamp = self._timestamp(self.db.now() if actual_start_at is None else actual_start_at)
        with self.db.transaction():
            session = self.get_session(session_id)
            if session["status"] != "confirmed":
                raise ValueError("Confirma la reserva antes de iniciar la asesoría.")
            self._save("sessions", session_id, {"status": "in_progress", "actual_start_at": stamp})
            self.db.audit("iniciar", "sessions", session_id, {"actual_start_at": stamp})
            return session_id

    def finish_session(
        self, session_id, actual_end_at=None, academic_notes="", incidents="", *, topic_ids=None, exercise_ids=None,
    ):
        stamp = self._timestamp(self.db.now() if actual_end_at is None else actual_end_at)
        with self.db.transaction():
            session = self.get_session(session_id)
            if session["status"] != "in_progress":
                raise ValueError("Solo se puede finalizar una asesoría en curso.")
            if stamp < session["actual_start_at"]:
                raise ValueError("La hora de finalización no puede ser anterior a la hora de inicio.")
            unresolved = [
                row["name"] for row in self.participants(session_id)
                if row["confirmed"] and row["attendance"] in {"absent", "excused"}
            ]
            if unresolved:
                names = ", ".join(unresolved)
                raise ValueError(f"Registra primero una decisión de cobro para las ausencias de {names}.")
            if topic_ids is not None:
                self._update_topics(session_id, topic_ids)
            if exercise_ids is not None:
                selection = _selection(exercise_ids)
                existing = tuple(row["id"] for row in self.session_exercises(session_id))
                self._validate_selection("exercises", selection, "el ejercicio", existing)
                self._link("session_exercises", "session_id", session_id, "exercise_id", selection)
            self._save(
                "sessions", session_id,
                {"status": "completed", "actual_end_at": stamp,
                 "academic_notes": _text(academic_notes), "incidents": _text(incidents)},
            )
            self.db.audit("finalizar", "sessions", session_id, {"actual_end_at": stamp})
            return session_id

    def set_attendance(self, session_id, student_id, attendance, arrival_at=..., departure_at=...):
        if attendance not in ATTENDANCE_STATES or attendance == "cancelled":
            raise ValueError("Registra las cancelaciones en el flujo de cancelación.")
        with self.db.transaction():
            session = self.get_session(session_id)
            participant = self._participant(session_id, student_id)
            if session["status"] not in OPEN_STATES | {"completed"} or not participant["confirmed"]:
                raise ValueError("Este registro de asistencia pertenece a una reserva cancelada o reprogramada.")
            if session["status"] == "completed" and attendance in {"absent", "excused"}:
                raise ValueError("Registra una decisión financiera mediante Cancelar o reprogramar.")
            arrival = participant["arrival_at"]
            departure = participant["departure_at"]
            if arrival_at is not ...:
                arrival = None if arrival_at is None else self._timestamp(arrival_at)
            elif attendance in {"present", "late"} and arrival is None:
                arrival = self._timestamp(self.db.now())
            if departure_at is not ...:
                departure = None if departure_at is None else self._timestamp(departure_at)
            if arrival is not None and departure is not None and departure < arrival:
                raise ValueError("La hora de retiro no puede ser anterior a la de llegada.")
            self.db.execute(
                """UPDATE session_participants SET attendance=?, arrival_at=?, departure_at=?
                   WHERE session_id=? AND student_id=?""",
                (attendance, arrival, departure, session_id, student_id),
            )
            self.db.audit(
                "asistencia", "sessions", session_id,
                {"student_id": student_id, "attendance": attendance, "arrival_at": arrival, "departure_at": departure},
            )

    def preview_extension(self, session_id, student_ids, minutes=30):
        session = self.get_session(session_id)
        if session["status"] != "in_progress":
            raise ValueError("El tiempo adicional solo se autoriza durante una asesoría en curso.")
        if type(minutes) is not int or minutes <= 0 or minutes % 30:
            raise ValueError("Elige uno o más bloques de 30 minutos.")
        student_ids = _selection(student_ids)
        if not student_ids:
            raise ValueError("Selecciona quiénes desean extender la asesoría.")

        selected = []
        extended = session["extended_minutes"]
        participants = {row["student_id"]: row for row in self.participants(session_id)}
        for student_id in student_ids:
            entry = participants.get(student_id)
            if entry is None or not entry["confirmed"] or entry["attendance"] in {"absent", "excused", "cancelled"}:
                raise ValueError("Solo los participantes confirmados que continúan pueden extender la asesoría.")
            if entry["departure_at"] is not None:
                raise ValueError(f"{entry['name']} ya se retiró de la asesoría.")
            previous = session["duration_minutes"] + entry["extension_minutes"]
            if previous + minutes > 180:
                raise ValueError("La duración total autorizada no puede superar tres horas.")
            tier = session["tariff_participant_count"]
            quote = self.rates.quote(tier, previous, session["rate_version_id"])
            new_quote = self.rates.quote(tier, previous + minutes, session["rate_version_id"])
            extra_cents = new_quote.price_cents - quote.price_cents
            if extra_cents < 0:
                raise ValueError("La tarifa histórica da una diferencia negativa. Utiliza un ajuste manual.")
            updated_extension = entry["extension_minutes"] + minutes
            extended = max(extended, updated_extension)
            charge = self.finance.charge_for(session_id, student_id)
            old_amount = charge["amount_cents"] if charge else entry["price_cents"]
            selected.append(
                {
                    "student_id": student_id, "name": entry["name"], "old_price_cents": old_amount,
                    "extra_cents": extra_cents, "new_price_cents": old_amount + extra_cents,
                    "extension_minutes": updated_extension,
                }
            )
        return {
            "extended_minutes": extended,
            "new_duration_minutes": session["duration_minutes"] + extended,
            "total_extra_cents": sum(entry["extra_cents"] for entry in selected),
            "participants": selected,
        }

    def _log_adjustment(self, session_id, student_id, action, reason, previous, resulting):
        self.db.execute(
            """INSERT INTO session_adjustments
               (session_id,student_id,occurred_at,action,reason,previous_cents,resulting_cents)
               VALUES (?,?,?,?,?,?,?)""",
            (session_id, student_id, self._timestamp(self.db.now()), action, reason, previous, resulting),
        )
        self.db.audit(
            "ajustar_asistencia", "sessions", session_id,
            {"student_id": student_id, "action": action, "previous_cents": previous,
             "resulting_cents": resulting, "reason": reason},
        )

    def extend_session(self, session_id, student_ids, minutes=30, reason="", allow_overlap=False):
        reason = _reason(reason)
        with self.db.transaction() as conn:
            session = self.get_session(session_id)
            preview = self.preview_extension(session_id, student_ids, minutes)
            if preview["extended_minutes"] > session["extended_minutes"] and not allow_overlap:
                base_end = datetime.fromisoformat(session["ends_at"])
                prior_end = base_end + timedelta(minutes=session["extended_minutes"])
                next_end = base_end + timedelta(minutes=preview["extended_minutes"])
                self._validate_conflict(self._timestamp(prior_end), self._timestamp(next_end), session_id)
            for entry in preview["participants"]:
                student_id = entry["student_id"]
                self.finance.adjust_charge_in(conn, session_id, student_id, entry["new_price_cents"], reason)
                self.db.execute(
                    """UPDATE session_participants SET price_cents=?, extension_minutes=?
                       WHERE session_id=? AND student_id=?""",
                    (entry["new_price_cents"], entry["extension_minutes"], session_id, student_id),
                )
                self._log_adjustment(
                    session_id, student_id, "extension", reason, entry["old_price_cents"], entry["new_price_cents"],
                )
            self._save("sessions", session_id, {"extended_minutes": preview["extended_minutes"]})
            self.db.audit("extender", "sessions", session_id, {**preview, "overlap_authorized": bool(allow_overlap)})
            return preview

    def adjust_participant(
        self, session_id, student_id, action, new_amount_cents=None, reason="", refund_method=None,
    ):
        reason = _reason(reason)
        with self.db.transaction() as conn:
            session = self.get_session(session_id)
            participant = self._participant(session_id, student_id)
            if session["status"] not in {"in_progress", "completed"} or not participant["confirmed"]:
                raise ValueError("Solo puedes ajustar el importe de un participante en una asesoría iniciada.")
            charge = self.finance.charge_for(session_id, student_id)
            previous = charge["amount_cents"] if charge else participant["price_cents"]
            if action == "maintain":
                resulting = previous
            elif action in {"reduce", "manual", "credit", "refund"}:
                if type(new_amount_cents) is not int or new_amount_cents < 0:
                    raise ValueError("El importe ajustado debe ser un número no negativo de centavos.")
                if action != "manual" and new_amount_cents >= previous:
                    raise ValueError("El importe ajustado debe ser inferior al importe anterior.")
                if action in {"credit", "refund"}:
                    if not charge or charge["applied_cents"] <= new_amount_cents:
                        raise ValueError("No hay un pago aplicado por encima del importe ajustado.")
                    self.finance.resolve_cancellation_in(
                        conn, session_id, student_id, action, reason,
                        charge_cents=new_amount_cents, refund_method=refund_method,
                    )
                else:
                    self.finance.adjust_charge_in(conn, session_id, student_id, new_amount_cents, reason)
                resulting = new_amount_cents
            else:
                raise ValueError("Selecciona una decisión para el ajuste individual.")
            self.db.execute(
                "UPDATE session_participants SET price_cents=? WHERE session_id=? AND student_id=?",
                (resulting, session_id, student_id),
            )
            self._log_adjustment(session_id, student_id, action, reason, previous, resulting)
            return {
                "old_price_cents": previous, "new_price_cents": resulting,
                "difference_cents": resulting - previous,
            }

    def classify_cancellation(self, session_id, occurred_at=None):
        session = self.get_session(session_id)
        cancelled_on = self._timestamp(self.db.now() if occurred_at is None else occurred_at)
        delta = datetime.fromisoformat(session["starts_at"]) - datetime.fromisoformat(cancelled_on)
        advance_minutes = int(delta.total_seconds() // 60)
        required_minutes = int(self.db.get_setting("cancellation_hours", 12)) * 60
        return {
            "is_advance": advance_minutes >= required_minutes,
            "advance_minutes": advance_minutes,
            "required_minutes": required_minutes,
            "occurred_at": cancelled_on,
        }

    def cancel_session(
        self, session_id, reason, decision, amount_cents=None, target_session_id=None, refund_method=None,
        student_id=None, no_show=False, *, occurred_at=None,
    ):
        reason = _reason(reason)
        if decision not in CANCELLATION_DECISIONS:
            raise ValueError("Selecciona la decisión financiera para la cancelación o la inasistencia.")
        if decision == "reschedule" and target_session_id is None:
            raise ValueError("Selecciona la nueva sesión para transferir el pago.")
        if decision != "reschedule" and target_session_id is not None:
            raise ValueError("Selecciona reprogramar si quieres transferir el pago a otra sesión.")
        with self.db.transaction() as conn:
            session = self.get_session(session_id)
            eligible_states = PLANNED_STATES
            if student_id is not None:
                eligible_states = OPEN_STATES | {"completed"}
            elif no_show:
                eligible_states = OPEN_STATES
            if session["status"] not in eligible_states:
                raise ValueError("Selecciona una asesoría abierta o registra una ausencia individual.")
            selected = [
                row for row in self.participants(session_id)
                if row["confirmed"] and (student_id is None or row["student_id"] == student_id)
            ]
            if not selected:
                raise ValueError("No hay participantes confirmados para cancelar.")
            if session["status"] in {"in_progress", "completed"} and any(
                row["arrival_at"] is not None or row["attendance"] in {"present", "late"} for row in selected
            ):
                raise ValueError("Un participante que ya llegó requiere un registro de retiro, no de inasistencia.")

            classification = self.classify_cancellation(session_id, occurred_at)
            if no_show:
                classification["is_advance"] = False
            result = []
            for participant in selected:
                selected_id = participant["student_id"]
                charge = self.finance.charge_for(session_id, selected_id)
                previous = charge["amount_cents"] if charge else participant["price_cents"]
                charge_id = self.finance.resolve_cancellation_in(
                    conn, session_id, selected_id, decision, reason, charge_cents=amount_cents,
                    target_session_id=target_session_id, refund_method=refund_method,
                )
                resulting = self.db.one("SELECT amount_cents FROM charges WHERE id=?", (charge_id,))["amount_cents"]
                cancellation_id = self._save(
                    "cancellations", None,
                    dict(
                        session_id=session_id, student_id=selected_id, occurred_at=classification["occurred_at"],
                        reason=reason, decision=decision, advance_minutes=classification["advance_minutes"],
                        is_advance=int(classification["is_advance"]), is_no_show=int(bool(no_show)),
                        previous_cents=previous, resulting_cents=resulting, target_session_id=target_session_id,
                    ),
                )
                self.db.execute(
                    """UPDATE session_participants SET confirmed=0, attendance=?, price_cents=?
                       WHERE session_id=? AND student_id=?""",
                    ("absent" if no_show else "cancelled", resulting, session_id, selected_id),
                )
                self.db.audit(
                    "inasistencia" if no_show else "cancelar", "cancellations", cancellation_id,
                    {"session_id": session_id, "student_id": selected_id, "decision": decision},
                )
                result.append(cancellation_id)
            confirmed = any(row["confirmed"] for row in self.participants(session_id))
            if not confirmed and session["status"] in OPEN_STATES:
                status = "no_show" if no_show else "rescheduled" if decision == "reschedule" else "cancelled"
                fields = {"status": status}
                if session["actual_start_at"] is not None:
                    fields["actual_end_at"] = max(session["actual_start_at"], classification["occurred_at"])
                self._save("sessions", session_id, fields)
                self.db.audit("cambiar_estado", "sessions", session_id, fields)
            return result

    def reprogram_session(
        self, session_id, *, starts_at, reason, student_id=None, duration_minutes=None, allow_overlap=False,
        no_show=False,
    ):
        reason = _reason(reason)
        with self.db.transaction():
            source = self.get_session(session_id)
            individual_absence = source["status"] in {"in_progress", "completed"} and student_id is not None
            if source["status"] not in PLANNED_STATES and not individual_absence:
                raise ValueError("Reprograma una asesoría abierta o la reserva de un alumno ausente.")
            selected = tuple(
                row["student_id"] for row in self.participants(session_id)
                if row["confirmed"] and (student_id is None or row["student_id"] == student_id)
            )
            replace_origin = not individual_absence and len(selected) == source["confirmed_count"]
            target_id = self.create_session(
                starts_at=starts_at, duration_minutes=source["duration_minutes"] if duration_minutes is None else duration_minutes,
                student_ids=selected, topic_ids=self.session_topics_ids(session_id), group_id=source["group_id"],
                location=source["location"], modality=source["modality"], payment_mode=source["payment_mode"],
                notes=source["notes"], status="confirmed" if individual_absence else source["status"], allow_overlap=allow_overlap,
                _replaced_session_id=session_id if replace_origin else None, _price_source_id=session_id,
            )[0]
            self.cancel_session(
                session_id, reason, "reschedule", target_session_id=target_id, student_id=student_id, no_show=no_show,
            )
            return target_id

    def list_cancellations(self, student_id=None, session_id=None):
        return self.db.query(
            """SELECT c.*, st.name AS student_name, s.starts_at FROM cancellations c
               JOIN students st ON st.id=c.student_id JOIN sessions s ON s.id=c.session_id
               WHERE (? IS NULL OR c.student_id=?) AND (? IS NULL OR c.session_id=?)
               ORDER BY c.occurred_at DESC, c.id DESC""",
            (student_id, student_id, session_id, session_id),
        )
