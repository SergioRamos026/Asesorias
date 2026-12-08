from datetime import datetime

from PySide6.QtCore import QDate, QLocale, QTimer, Qt
from PySide6.QtGui import QTextCharFormat
from PySide6.QtWidgets import (
    QCalendarWidget,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QSpinBox,
    QSplitter,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ..operations import ATTENDANCE_STATES as ATTENDANCE
from ..operations import SESSION_STATES as STATES
from ..operations import ScheduleConflict
from .common import money
from .ops_widgets import (
    Checks,
    Choices,
    DateField,
    DateTimeField,
    FormDialog,
    MoneyField,
    ReadOnlyTable,
    ask,
    button,
    date_text,
    field_date,
    notes_field,
    primary_button,
    run_action,
    toolbar,
)

SESSION_COLORS = {
    STATES["pending"]: "#dfab37",
    STATES["confirmed"]: "#3eaa91",
    STATES["in_progress"]: "#3a9ddd",
    STATES["completed"]: "#399d77",
    STATES["cancelled"]: "#d97b6d",
    STATES["rescheduled"]: "#9b7bd3",
    STATES["no_show"]: "#d97b6d",
}
ATTENDANCE_COLORS = {
    ATTENDANCE["present"]: "#399d77",
    ATTENDANCE["late"]: "#dfab37",
    ATTENDANCE["absent"]: "#d97b6d",
    ATTENDANCE["cancelled"]: "#b3a1b1",
}
PAYMENT_MODES = [
    ("Sin definir", ""),
    ("Al reservar", "Al reservar"),
    ("Antes de comenzar", "Antes de comenzar"),
    ("Al finalizar", "Al finalizar"),
    ("Pago parcial", "Pago parcial"),
    ("Pago pendiente", "Pago pendiente"),
]
DURATIONS = [
    ("1 hora", 60),
    ("1 hora y 30 min", 90),
    ("2 horas", 120),
    ("2 horas y 30 min", 150),
    ("3 horas", 180),
]


def value(row, field, default=""):
    return dict(row).get(field, default)


def status_options(mapping):
    return [(label, code) for code, label in mapping.items()]


def entity_options(rows, text="name"):
    return [(row[text], row["id"]) for row in rows]


def session_date(row, field="starts_at"):
    iso = value(row, field)
    return date_text(iso, True), iso or ""


def formatted_amount(cents):
    return money(cents), cents


def now_text(service):
    moment = service.db.now()
    return moment.isoformat() if hasattr(moment, "isoformat") else str(moment)


def append_date(label, time, checked):
    field = QHBoxLayout()
    field.addWidget(time, 1)
    field.addWidget(checked)
    time.setEnabled(checked.isChecked())
    checked.toggled.connect(time.setEnabled)
    return label, field


def optional_datetime(parent, label, current, fallback):
    time = DateTimeField(current or fallback)
    checked = QCheckBox("Registrar")
    checked.setChecked(bool(current))
    parent.form.addRow(*append_date(label, time, checked))
    return lambda: time.value() if checked.isChecked() else None


def table_panel(table):
    panel = QWidget()
    layout = QVBoxLayout(panel)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.addWidget(table)
    return panel


def simple_dialog(parent, title, content, width=820, height=490):
    dialog = QDialog(parent)
    dialog.setWindowTitle(title)
    dialog.resize(width, height)
    layout = QVBoxLayout(dialog)
    layout.addWidget(content)
    close = QDialogButtonBox()
    close.addButton("Cerrar", QDialogButtonBox.ButtonRole.RejectRole)
    close.rejected.connect(dialog.reject)
    layout.addWidget(close)
    dialog.exec()


class DirectoryPage(QWidget):
    def __init__(self, headers, search_placeholder, parent=None):
        super().__init__(parent)
        self.layout = QVBoxLayout(self)
        self.layout.setContentsMargins(0, 0, 0, 0)
        self.search = QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.setPlaceholderText(search_placeholder)
        self.active = Choices([("Activos", True), ("Archivados", False), ("Todos", None)], True)
        self.table = ReadOnlyTable(headers)
        self.actions = toolbar()
        self.layout.addLayout(self.actions)
        self.filters = toolbar(self.active)
        self.filters.insertWidget(0, self.search, 1)
        self.layout.addLayout(self.filters)
        self.layout.addWidget(self.table, 1)
        self.count = QLabel()
        self.layout.addWidget(self.count)
        self.search.textChanged.connect(self.refresh)
        self.active.currentIndexChanged.connect(self.refresh)

    def selected_action(self, label, action):
        control = button(label, lambda: action(self.table.identity()))
        control.setEnabled(False)
        self.table.itemSelectionChanged.connect(
            lambda: control.setEnabled(self.table.identity() is not None)
        )
        self.actions.insertWidget(self.actions.count() - 1, control)
        return control


class StudentsPage(DirectoryPage):
    def __init__(self, operations, finance, academic, parent=None):
        super().__init__(
            ["Alumno", "Teléfono", "Correo", "Institución", "Carrera o grado", "Grupo", "Alta", "Estado"],
            "Buscar por nombre, teléfono, correo o institución",
            parent,
        )
        self.operations = operations
        self.finance = finance
        self.academic = academic
        self.actions.insertWidget(0, primary_button("Nuevo alumno", self.edit_student))
        self.selected_action("Editar", self.edit_student)
        self.selected_action("Expediente", self.profile)
        self.selected_action("Estado de cuenta", self.statement)
        self.selected_action("Progreso académico", self.progress)
        self.archive_button = self.selected_action("Archivar", self.toggle_archive)
        self.table.itemSelectionChanged.connect(self._update_archive)
        self.table.itemDoubleClicked.connect(lambda: self.profile(self.table.identity()))
        self.refresh()

    def refresh(self):
        rows = self.operations.list_students(self.search.text(), self.active.value())
        self.table.fill([
            (
                row["id"],
                (
                    row["name"],
                    row["phone"],
                    row["email"],
                    row["institution"],
                    row["grade"],
                    row["school_group"],
                    (date_text(row["registered_on"]), row["registered_on"]),
                    "Activo" if row["active"] else "Archivado",
                ),
            )
            for row in rows
        ])
        self.count.setText(f"{len(rows)} alumnos")

    def edit_student(self, student_id=None):
        row = dict(self.operations.get_student(student_id)) if student_id else {}
        dialog = FormDialog(self, "Editar alumno" if student_id else "Nuevo alumno")
        fields = {
            "name": "Nombre completo",
            "phone": "Teléfono",
            "email": "Correo electrónico",
            "institution": "Institución educativa",
            "grade": "Carrera o grado",
            "school_group": "Grupo escolar",
        }
        inputs = {}
        for key, label in fields.items():
            inputs[key] = QLineEdit(row.get(key) or "")
            dialog.form.addRow(label, inputs[key])
        registered = DateField(row.get("registered_on") or now_text(self.operations))
        notes = notes_field(row.get("notes"), 100)
        dialog.form.addRow("Fecha de registro", registered)
        dialog.form.addRow("Observaciones", notes)

        def save():
            details = {key: field.text().strip() for key, field in inputs.items()}
            self.operations.save_student(
                student_id,
                **details,
                registered_on=registered.value(),
                notes=notes.toPlainText().strip(),
            )

        dialog.save(save)
        inputs["name"].setFocus()
        if dialog.exec():
            self.refresh()

    def _update_archive(self):
        student_id = self.table.identity()
        if student_id is not None:
            active = self.operations.get_student(student_id)["active"]
            self.archive_button.setText("Archivar" if active else "Reactivar")

    def toggle_archive(self, student_id):
        row = self.operations.get_student(student_id)
        active = bool(row["active"])
        verb = "Archivar" if active else "Reactivar"
        if ask(self, verb, f"¿{verb} a {row['name']}?"):
            run_action(
                self,
                lambda: self.operations.save_student(student_id, active=not active),
                self.refresh,
            )

    def profile(self, student_id):
        row = self.operations.get_student(student_id)
        tabs = QTabWidget()
        overview = QWidget()
        layout = QVBoxLayout(overview)
        details = QLabel(
            f"Teléfono  {row['phone'] or '—'}\n"
            f"Correo  {row['email'] or '—'}\n"
            f"Institución  {row['institution'] or '—'}\n"
            f"Carrera o grado  {row['grade'] or '—'}\n"
            f"Grupo escolar  {row['school_group'] or '—'}\n"
            f"Fecha de registro  {date_text(row['registered_on'])}"
        )
        details.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(details)
        notes = notes_field(row["notes"], 105)
        notes.setReadOnly(True)
        layout.addWidget(QLabel("Observaciones"))
        layout.addWidget(notes)
        layout.addStretch()
        layout.addLayout(toolbar(
            button("Progreso académico", lambda: self.progress(student_id)),
            button("Estado de cuenta", lambda: self.statement(student_id)),
        ))
        tabs.addTab(overview, "Datos generales")
        history = ReadOnlyTable(["Fecha", "Estado", "Asistencia", "Llegada", "Retiro", "Importe"])
        history.fill([
            (
                session["id"],
                (
                    session_date(session),
                    STATES.get(session["status"], session["status"]),
                    ATTENDANCE.get(value(session, "attendance"), ""),
                    session_date(session, "arrival_at"),
                    session_date(session, "departure_at"),
                    formatted_amount(value(session, "student_price_cents", 0) or 0),
                ),
            )
            for session in self.operations.list_sessions(student_id=student_id)
        ])
        tabs.addTab(table_panel(history), "Asesorías y asistencia")
        simple_dialog(self, f"Expediente de {row['name']}", tabs)

    def statement(self, student_id):
        from .finance import StatementDialog

        StatementDialog(self.finance, self.operations, student_id, self).exec()

    def progress(self, student_id):
        from .academic import StudentProgressDialog

        StudentProgressDialog(self.academic, self.operations, student_id, self).exec()


class GroupsPage(DirectoryPage):
    def __init__(self, operations, parent=None):
        super().__init__(
            ["Grupo", "Tipo", "Integrantes", "Horario habitual", "Creación", "Estado"],
            "Buscar por nombre o identificador",
            parent,
        )
        self.operations = operations
        self.actions.insertWidget(0, primary_button("Nuevo grupo", self.edit_group))
        self.selected_action("Editar", self.edit_group)
        self.selected_action("Historial", self.history)
        self.archive_button = self.selected_action("Archivar", self.toggle_archive)
        self.table.itemSelectionChanged.connect(self._update_archive)
        self.table.itemDoubleClicked.connect(lambda: self.edit_group(self.table.identity()))
        self.refresh()

    def refresh(self):
        rows = self.operations.list_groups(self.search.text(), self.active.value())
        self.table.fill([
            (
                row["id"],
                (
                    row["name"],
                    "Permanente" if row["kind"] == "permanent" else "Temporal",
                    row["member_count"],
                    row["usual_schedule"],
                    (date_text(row["created_on"]), row["created_on"]),
                    "Activo" if row["active"] else "Archivado",
                ),
            )
            for row in rows
        ])
        self.count.setText(f"{len(rows)} grupos")

    def edit_group(self, group_id=None):
        row = dict(self.operations.get_group(group_id)) if group_id else {}
        dialog = FormDialog(self, "Editar grupo" if group_id else "Nuevo grupo")
        name = QLineEdit(row.get("name") or "")
        kind = Choices([("Permanente", "permanent"), ("Temporal", "temporary")], row.get("kind"))
        schedule = QLineEdit(row.get("usual_schedule") or "")
        people = [person["student_id"] for person in self.operations.group_members(group_id)] if group_id else []
        topics = [topic["topic_id"] for topic in self.operations.group_topics(group_id)] if group_id else []
        student_rows = [
            student for student in self.operations.list_students()
            if student["active"] or student["id"] in people
        ]
        topic_rows = [
            topic for topic in self.operations.list_topics()
            if topic["active"] or topic["id"] in topics
        ]
        members = Checks(entity_options(student_rows), people)
        thematic = Checks(entity_options(topic_rows), topics, 100)
        notes = notes_field(row.get("notes"), 72)
        dialog.form.addRow("Nombre", name)
        dialog.form.addRow("Tipo de grupo", kind)
        dialog.form.addRow("Horario habitual", schedule)
        dialog.form.addRow("Integrantes", members)
        dialog.form.addRow("Temas", thematic)
        dialog.form.addRow("Observaciones", notes)
        dialog.save(
            lambda: self.operations.save_group(
                group_id,
                name=name.text().strip(),
                kind=kind.value(),
                usual_schedule=schedule.text().strip(),
                notes=notes.toPlainText().strip(),
                student_ids=members.values(),
                topic_ids=thematic.values(),
            )
        )
        if dialog.exec():
            self.refresh()

    def _update_archive(self):
        group_id = self.table.identity()
        if group_id is not None:
            active = self.operations.get_group(group_id)["active"]
            self.archive_button.setText("Archivar" if active else "Reactivar")

    def toggle_archive(self, group_id):
        row = self.operations.get_group(group_id)
        active = bool(row["active"])
        verb = "Archivar" if active else "Reactivar"
        if ask(self, verb, f"¿{verb} el grupo {row['name']}?"):
            run_action(
                self,
                lambda: self.operations.save_group(group_id, active=not active),
                self.refresh,
            )

    def history(self, group_id):
        group = self.operations.get_group(group_id)
        table = ReadOnlyTable(["Inicio", "Duración", "Participantes", "Estado", "Lugar"])
        table.fill([
            (
                row["id"],
                (
                    session_date(row),
                    row["duration_minutes"],
                    row["participant_count"],
                    STATES[row["status"]],
                    row["location"],
                ),
            )
            for row in self.operations.list_sessions(group_id=group_id)
        ])
        simple_dialog(self, f"Historial de {group['name']}", table_panel(table))


class SchedulePage(QWidget):
    def __init__(self, operations, parent=None):
        super().__init__(parent)
        self.operations = operations
        self.layout = QVBoxLayout(self)
        self.layout.setContentsMargins(0, 0, 0, 0)
        self.controls = toolbar()
        self.layout.addLayout(self.controls)
        self.search = QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.setPlaceholderText("Buscar por alumno, grupo, lugar o notas")
        self.status = Choices([("Todos los estados", None), *status_options(STATES)])
        self.filters = toolbar(self.status)
        self.filters.insertWidget(0, self.search, 1)
        self.layout.addLayout(self.filters)
        self.sessions = ReadOnlyTable(
            ["Inicio", "Fin", "Estado", "Grupo", "Alumnos", "Por alumno", "Total", "Lugar o modalidad"]
        )
        self.sessions.itemDoubleClicked.connect(lambda: self.details(self.sessions.identity()))
        self.search.textChanged.connect(self.refresh)
        self.status.currentIndexChanged.connect(self.refresh)

    def section_action(self, row, label, action, states=None):
        def invoke():
            selected = self.sessions.identity()
            if selected is not None:
                action(selected)

        control = button(label, invoke)
        row.insertWidget(row.count() - 1, control)

        def toggle():
            selected = self.sessions.identity()
            enabled = selected is not None
            if enabled and states:
                enabled = self.operations.get_session(selected)["status"] in states
            control.setEnabled(enabled)

        self.sessions.itemSelectionChanged.connect(toggle)
        toggle()
        return control

    def fill(self, rows):
        self.sessions.fill([
            (
                row["id"],
                (
                    session_date(row),
                    session_date(row, "effective_ends_at"),
                    STATES[row["status"]],
                    value(row, "group_name"),
                    value(row, "confirmed_count", row["participant_count"]),
                    formatted_amount(row["agreed_price_cents"]),
                    formatted_amount(row["total_cents"]),
                    " · ".join(filter(None, (row["modality"], row["location"]))),
                ),
            )
            for row in rows
        ])
        self.sessions.tint_states(2, SESSION_COLORS)

    def interval(self):
        return None, None

    def refresh(self):
        start, end = self.interval()
        rows = self.operations.list_sessions(
            start=start,
            end=end,
            search=self.search.text(),
            status=self.status.value(),
        )
        self.fill(rows)
        return rows

    def confirm(self, session_id):
        if ask(self, "Confirmar asesoría", "¿Confirmas el horario, los participantes y la cotización?"):
            run_action(self, lambda: self.operations.confirm_session(session_id), self.refresh)

    def retry_conflict(self, call):
        try:
            return call(False)
        except ScheduleConflict as exc:
            if not ask(self, "Conflicto de horario", f"{exc}\n\n¿Autorizar la superposición?"):
                raise ValueError("El horario sigue sin cambios.") from exc
        return call(True)

    def details(self, session_id):
        session = self.operations.get_session(session_id)
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.addWidget(QLabel(
            f"{date_text(session['starts_at'], True)} — {date_text(session['effective_ends_at'], True)}   "
            f"·   {STATES[session['status']]}"
        ))
        metadata = QLabel(
            "\n".join(filter(None, [
                value(session, "group_name"),
                f"{session['modality']} · {session['location']}".strip(" ·"),
                str(session["payment_mode"] or ""),
                ", ".join(str(topic["name"]) for topic in self.operations.session_topics(session_id)),
                f"Importe total  {money(session['total_cents'])}",
            ]))
        )
        metadata.setTextFormat(Qt.TextFormat.PlainText)
        metadata.setWordWrap(True)
        layout.addWidget(metadata)
        if session["actual_start_at"]:
            start = datetime.fromisoformat(session["actual_start_at"])
            actual = f"Inicio real  {date_text(start, True)}"
            if session["actual_end_at"]:
                end = datetime.fromisoformat(session["actual_end_at"])
                minutes = int((end - start).total_seconds() // 60)
                actual += f"   ·   Fin real  {date_text(end, True)}   ·   Duración real  {minutes} min"
            layout.addWidget(QLabel(actual))
        table = ReadOnlyTable(["Participante", "Confirmado", "Asistencia", "Llegada", "Retiro", "Importe"])
        table.fill([
            (
                row["student_id"],
                (
                    row["name"],
                    "Sí" if row["confirmed"] else "No",
                    ATTENDANCE.get(row["attendance"], row["attendance"]),
                    session_date(row, "arrival_at"),
                    session_date(row, "departure_at"),
                    formatted_amount(row["price_cents"]),
                ),
            )
            for row in self.operations.participants(session_id)
        ])
        layout.addWidget(table, 1)
        notes = [
            str(session["notes"] or ""),
            str(value(session, "academic_notes") or ""),
            str(value(session, "incidents") or ""),
        ]
        if any(notes):
            field = notes_field("\n\n".join(filter(None, notes)), 100)
            field.setReadOnly(True)
            layout.addWidget(field)
        simple_dialog(self, f"Asesoría {session_id}", content)

    def edit_session(self, session_id=None):
        row = dict(self.operations.get_session(session_id)) if session_id else {}
        editable_time = not row or row["status"] in ("pending", "confirmed")
        dialog = FormDialog(self, "Editar asesoría" if session_id else "Reservar asesoría", width=570)
        default_start = QDate.currentDate() if not hasattr(self, "calendar") else self.calendar.selectedDate()
        current_clock = now_text(self.operations)[11:16] or "09:00"
        starts = DateTimeField(row.get("starts_at") or f"{default_start.toString('yyyy-MM-dd')}T{current_clock}")
        durations = Choices(DURATIONS, row.get("duration_minutes", 60))
        groups = Choices(
            [("Sin grupo asociado", None), *entity_options(self.operations.list_groups())],
            row.get("group_id"),
        )
        picked = [topic["id"] for topic in self.operations.session_topics(session_id)] if session_id else []
        topics = Checks(entity_options([
            topic for topic in self.operations.list_topics()
            if topic["active"] or topic["id"] in picked
        ]), picked, 86)
        participants = Checks(entity_options(self.operations.list_students(active=True)), height=100)
        place = QLineEdit(row.get("location") or "")
        modality = QLineEdit(row.get("modality") or "")
        mode = row.get("payment_mode") or ""
        choices = list(PAYMENT_MODES)
        if mode and all(code != mode for _, code in choices):
            choices.append((mode, mode))
        payment = Choices(choices, mode)
        notes = notes_field(row.get("notes"), 62)
        initial = Choices(status_options({"pending": STATES["pending"], "confirmed": STATES["confirmed"]}))
        repeats = QSpinBox()
        repeats.setRange(1, 75)
        every = QSpinBox()
        every.setRange(1, 365)
        every.setValue(7)
        every.setSuffix(" días")
        every.setEnabled(False)
        repeats.valueChanged.connect(lambda count: every.setEnabled(count > 1))
        dialog.form.addRow("Fecha y hora de inicio", starts)
        dialog.form.addRow("Duración", durations)
        dialog.form.addRow("Grupo asociado", groups)
        if not session_id:
            dialog.form.addRow("Participantes confirmados", participants)
            estimate = QLabel()
            estimate.setWordWrap(True)
            dialog.form.addRow("Cotización por asesoría", estimate)

            def show_quote():
                count = len(participants.values())
                if count:
                    quote = self.operations.rates.quote(count, durations.value())
                    estimate.setText(
                        f"{money(quote.price_cents)} por alumno · {money(quote.total_cents)} en total"
                    )
                else:
                    estimate.setText("Selecciona a los participantes confirmados.")

            participants.itemChanged.connect(show_quote)
            durations.currentIndexChanged.connect(show_quote)
            show_quote()

            def fill_group():
                group_id = groups.value()
                if group_id:
                    participants.choose([
                        member["student_id"]
                        for member in self.operations.group_members(group_id)
                        if member["active"]
                    ])
                    topics.choose([
                        topic["topic_id"]
                        for topic in self.operations.group_topics(group_id)
                        if topic["active"]
                    ])

            groups.currentIndexChanged.connect(fill_group)
        dialog.form.addRow("Temas", topics)
        dialog.form.addRow("Lugar", place)
        dialog.form.addRow("Modalidad", modality)
        dialog.form.addRow("Modalidad de pago", payment)
        dialog.form.addRow("Observaciones", notes)
        if not session_id:
            dialog.form.addRow("Estado inicial", initial)
            dialog.form.addRow("Número de reservaciones", repeats)
            dialog.form.addRow("Intervalo de repetición", every)
        for widget in (starts, durations, groups, payment):
            widget.setEnabled(editable_time)

        def save():
            common = {
                "topic_ids": topics.values(),
                "location": place.text().strip(),
                "modality": modality.text().strip(),
                "notes": notes.toPlainText().strip(),
            }
            if editable_time:
                common.update(
                    {
                        "starts_at": starts.value(),
                        "duration_minutes": durations.value(),
                        "group_id": groups.value(),
                        "payment_mode": payment.value(),
                    }
                )
            if not session_id:
                self.retry_conflict(lambda overlap: self.operations.create_session(
                    **common,
                    student_ids=participants.values(),
                    status=initial.value(),
                    repeat_count=repeats.value(),
                    repeat_every_days=every.value(),
                    allow_overlap=overlap,
                ))
                return
            if editable_time and durations.value() != row["duration_minutes"]:
                ids = [
                    person["student_id"]
                    for person in self.operations.participants(session_id)
                    if person["confirmed"]
                ]
                quote = self.operations.preview_reprice(session_id, ids, duration_minutes=durations.value())
                if not self.accept_quote(quote):
                    raise ValueError("Confirma la nueva tarifa antes de cambiar la duración.")
            self.retry_conflict(
                lambda overlap: self.operations.update_session(session_id, **common, allow_overlap=overlap)
            )

        dialog.save(save)
        if dialog.exec():
            self.refresh()

    def accept_quote(self, quote):
        return ask(
            self,
            "Confirmar la cotización",
            f"Precio original por alumno  {money(quote['old_price_cents'])}\n"
            f"Nuevo precio por alumno  {money(quote['new_price_cents'])}\n"
            f"Diferencia por alumno  {money(quote['difference_per_student_cents'])}\n\n"
            f"Ingreso original  {money(quote['old_total_cents'])}\n"
            f"Ingreso nuevo  {money(quote['new_total_cents'])}\n"
            f"Diferencia total  {money(quote['difference_total_cents'])}\n\n"
            "¿Confirmas el cambio de cotización para comunicarlo a los alumnos?",
        )

    def reprice(self, session_id):
        previous = [
            participant["student_id"]
            for participant in self.operations.participants(session_id)
            if participant["confirmed"]
        ]
        dialog = FormDialog(self, "Cambiar participantes", "Revisar cotización")
        people = [
            (row["name"], row["id"])
            for row in self.operations.list_students()
            if row["active"] or row["id"] in previous
        ]
        participants = Checks(people, previous, 220)
        dialog.form.addRow("Participantes confirmados", participants)

        def save():
            quote = self.operations.preview_reprice(session_id, participants.values())
            if not self.accept_quote(quote):
                raise ValueError("La cotización sigue sin cambios.")
            self.operations.reprice(session_id, participants.values())

        dialog.save(save)
        if dialog.exec():
            self.refresh()

    def cancel(self, session_id):
        row = self.operations.get_session(session_id)
        classification = self.operations.classify_cancellation(session_id)
        dialog = FormDialog(self, "Cancelar o registrar inasistencia", "Registrar decisión")
        locked = row["status"] in {"in_progress", "completed"}
        people = [] if locked else [("Toda la asesoría", None)]
        people += [
            (participant["name"], participant["student_id"])
            for participant in self.operations.participants(session_id)
            if participant["confirmed"] and (
                not locked or (
                    not participant["arrival_at"] and participant["attendance"] not in {"present", "late"}
                )
            )
        ]
        if not people:
            QMessageBox.information(
                self, "Cancelar o reprogramar", "Todos los participantes confirmados registraron su llegada."
            )
            return
        person = Choices(people)
        reason = notes_field(height=75)
        kind = Choices([("Cancelación", False), ("Inasistencia", True)], locked)
        decision = Choices([
            ("Seleccionar una decisión", None),
            ("Cobrar la totalidad", "full"),
            ("Cobrar una parte", "partial"),
            ("No cobrar", "waive"),
            ("Reembolsar", "refund"),
            ("Convertir en saldo a favor", "credit"),
            ("Reprogramar", "reschedule"),
        ])
        amount = MoneyField()
        method = Choices(self.payment_methods())
        start = DateTimeField(row["starts_at"])
        deadline_hours = classification["required_minutes"] / 60
        timing = "Cancelación anticipada" if classification["is_advance"] else "Fuera del plazo anticipado"
        dialog.form.addRow("Plazo de aviso", QLabel(f"{timing} · {deadline_hours:g} h"))
        dialog.form.addRow("Alcance", person)
        dialog.form.addRow("Tipo", kind)
        dialog.form.addRow("Motivo", reason)
        dialog.form.addRow("Decisión", decision)
        dialog.form.addRow("Importe final por alumno (MXN)", amount)
        dialog.form.addRow("Método de devolución", method)
        dialog.form.addRow("Nuevo inicio", start)

        def toggle():
            dialog.form.setRowVisible(amount, decision.value() == "partial")
            dialog.form.setRowVisible(method, decision.value() == "refund")
            dialog.form.setRowVisible(start, decision.value() == "reschedule")

        decision.currentIndexChanged.connect(toggle)
        toggle()

        def save():
            choice = decision.value()
            why = reason.toPlainText().strip()
            if not choice:
                raise ValueError("Selecciona una decisión financiera.")
            if choice == "reschedule":
                self.retry_conflict(lambda overlap: self.operations.reprogram_session(
                    session_id,
                    starts_at=start.value(),
                    student_id=person.value(),
                    reason=why,
                    allow_overlap=overlap,
                    no_show=kind.value(),
                ))
                return
            self.operations.cancel_session(
                session_id,
                reason=why,
                decision=choice,
                amount_cents=amount.cents() if choice == "partial" else None,
                refund_method=method.value() if choice == "refund" else None,
                student_id=person.value(),
                no_show=kind.value(),
            )

        dialog.save(save)
        if dialog.exec():
            self.refresh()
            remaining = [
                participant
                for participant in self.operations.participants(session_id)
                if participant["confirmed"] and participant["attendance"] != "cancelled"
            ]
            if (
                person.value() is not None
                and remaining
                and row["status"] in ("pending", "confirmed")
                and ask(self, "Actualizar cotización", "¿Revisar la cotización para los participantes restantes?")
            ):
                self.reprice(session_id)

    def payment_methods(self):
        methods = self.operations.db.get_setting("payment_methods", ["Efectivo", "Transferencia bancaria", "Otros"])
        return [(item, item) for item in methods if item.casefold() != "saldo a favor"]


class AgendaPage(SchedulePage):
    def __init__(self, operations, parent=None):
        super().__init__(operations, parent)
        self.calendar = QCalendarWidget()
        self.calendar.setLocale(QLocale("es_MX"))
        self.calendar.setSelectedDate(field_date(now_text(operations)))
        self.calendar.setGridVisible(True)
        self.calendar.setVerticalHeaderFormat(QCalendarWidget.VerticalHeaderFormat.NoVerticalHeader)
        self.calendar.setFirstDayOfWeek(Qt.DayOfWeek.Monday)
        self.mode = Choices([("Día", "day"), ("Semana", "week"), ("Mes", "month")])
        self.period = QLabel()
        self.filters.insertWidget(0, self.mode)
        self.controls.insertWidget(0, primary_button("Reservar asesoría", self.edit_session))
        self.section_action(self.controls, "Editar", self.edit_session, {"pending", "confirmed"})
        self.section_action(self.controls, "Confirmar", self.confirm, {"pending"})
        self.section_action(self.controls, "Participantes", self.reprice, {"pending", "confirmed"})
        self.section_action(self.controls, "Cancelar o reprogramar", self.cancel, {"pending", "confirmed"})
        self.section_action(self.controls, "Detalle", self.details)
        split = QSplitter()
        calendar_panel = QWidget()
        calendar_layout = QVBoxLayout(calendar_panel)
        calendar_layout.setContentsMargins(0, 0, 0, 0)
        calendar_layout.addWidget(self.calendar)
        calendar_layout.addWidget(button("Hoy", self.go_today))
        calendar_layout.addStretch()
        split.addWidget(calendar_panel)
        split.addWidget(self.sessions)
        split.setSizes([310, 730])
        split.setStretchFactor(1, 1)
        self.layout.addWidget(self.period)
        self.layout.addWidget(split, 1)
        self.calendar.selectionChanged.connect(self.refresh)
        self.calendar.currentPageChanged.connect(self._highlight)
        self.mode.currentIndexChanged.connect(self.refresh)
        self.refresh()

    def interval(self):
        selected = self.calendar.selectedDate()
        if self.mode.value() == "day":
            start = end = selected
        elif self.mode.value() == "week":
            start = selected.addDays(1 - selected.dayOfWeek())
            end = start.addDays(6)
        else:
            start = QDate(selected.year(), selected.month(), 1)
            end = start.addDays(start.daysInMonth() - 1)
        self.period.setText(f"{start.toString('dd/MM/yyyy')} — {end.toString('dd/MM/yyyy')}")
        return start.toString("yyyy-MM-dd"), end.toString("yyyy-MM-dd")

    def refresh(self):
        super().refresh()
        self._highlight(self.calendar.yearShown(), self.calendar.monthShown())

    def _highlight(self, year, month):
        first = QDate(year, month, 1)
        last = first.addDays(first.daysInMonth() - 1)
        self.calendar.setDateTextFormat(QDate(), QTextCharFormat())
        dates = {
            str(row["starts_at"])[:10]
            for row in self.operations.list_sessions(
                start=first.toString("yyyy-MM-dd"), end=last.toString("yyyy-MM-dd")
            )
            if row["status"] not in {"cancelled", "rescheduled", "no_show"}
        }
        mark = QTextCharFormat()
        mark.setFontWeight(700)
        mark.setFontUnderline(True)
        for day in dates:
            self.calendar.setDateTextFormat(QDate.fromString(day, "yyyy-MM-dd"), mark)

    def go_today(self):
        self.calendar.setSelectedDate(field_date(now_text(self.operations)))


class SessionsPage(SchedulePage):
    def __init__(self, operations, finance, academic, parent=None):
        super().__init__(operations, parent)
        self.finance = finance
        self.academic = academic
        today = field_date(now_text(operations))
        self.start_date = DateField(today.addDays(-30))
        self.end_date = DateField(today.addDays(30))
        self.date_filter = QCheckBox("Filtrar fechas")
        self.date_filter.setChecked(True)
        self.filters.insertWidget(0, self.start_date)
        self.filters.insertWidget(1, self.end_date)
        self.filters.insertWidget(2, self.date_filter)
        self.start_date.dateChanged.connect(self.refresh)
        self.end_date.dateChanged.connect(self.refresh)
        self.date_filter.toggled.connect(self._filter_changed)
        self.section_action(self.controls, "Editar asesoría", self.edit_session, {"pending", "confirmed", "in_progress", "completed"})
        self.section_action(self.controls, "Confirmar", self.confirm, {"pending"})
        self.section_action(self.controls, "Iniciar", self.start, {"confirmed"})
        self.section_action(self.controls, "Finalizar", self.finish, {"in_progress"})
        self.section_action(self.controls, "Extender", self.extend, {"in_progress"})
        self.section_action(self.controls, "Cancelar o reprogramar", self.cancel, {"pending", "confirmed", "in_progress", "completed"})
        self.section_action(self.controls, "Cobros y pagos", self.payments)
        self.participants = ReadOnlyTable(["Alumno", "Asistencia", "Llegada", "Retiro", "Min extra", "Importe"])
        self.participants.itemDoubleClicked.connect(lambda: self.attendance())
        self.clock = QLabel("Selecciona una asesoría")
        self.clock.setObjectName("sessionClock")
        self.clock.setTextFormat(Qt.TextFormat.PlainText)
        self.clock.setStyleSheet("font-size: 17px; font-weight: 600;")
        self.actions = toolbar(self.clock)
        for label, function in [("Asistencia", self.attendance), ("Ajuste individual", self.adjust)]:
            control = button(label, function)
            self.actions.insertWidget(self.actions.count() - 1, control)
            control.setEnabled(False)
            self.participants.itemSelectionChanged.connect(
                lambda widget=control: widget.setEnabled(self.participants.identity() is not None)
            )
        self.section_action(self.actions, "Ejercicios", self.exercises)
        bottom = QWidget()
        lower_layout = QVBoxLayout(bottom)
        lower_layout.setContentsMargins(0, 4, 0, 0)
        lower_layout.addLayout(self.actions)
        lower_layout.addWidget(self.participants, 1)
        split = QSplitter(Qt.Orientation.Vertical)
        split.addWidget(self.sessions)
        split.addWidget(bottom)
        split.setSizes([350, 230])
        self.layout.addWidget(split, 1)
        self.sessions.itemSelectionChanged.connect(self.show_people)
        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self.update_clock)
        self.timer.start()
        self.refresh()

    def _filter_changed(self, checked):
        self.start_date.setEnabled(checked)
        self.end_date.setEnabled(checked)
        self.refresh()

    def interval(self):
        if not self.date_filter.isChecked():
            return None, None
        return tuple(sorted((self.start_date.value(), self.end_date.value())))

    def refresh(self):
        super().refresh()
        self.show_people()

    def show_people(self):
        session_id = self.sessions.identity()
        rows = self.operations.participants(session_id) if session_id else []
        self.participants.fill([
            (
                person["student_id"],
                (
                    person["name"],
                    ATTENDANCE.get(person["attendance"], person["attendance"]),
                    session_date(person, "arrival_at"),
                    session_date(person, "departure_at"),
                    person["extension_minutes"],
                    formatted_amount(person["price_cents"]),
                ),
            )
            for person in rows
        ])
        self.participants.tint_states(1, ATTENDANCE_COLORS)
        self.update_clock()

    def update_clock(self):
        session_id = self.sessions.identity()
        if not session_id:
            self.clock.setText("Selecciona una asesoría")
            return
        session = self.operations.get_session(session_id)
        start = value(session, "actual_start_at")
        if not start:
            self.clock.setText(STATES[session["status"]])
            return
        end = value(session, "actual_end_at") or now_text(self.operations)
        begin = datetime.fromisoformat(str(start))
        finish = datetime.fromisoformat(str(end))
        if begin.tzinfo is None or finish.tzinfo is None:
            begin = begin.replace(tzinfo=None)
            finish = finish.replace(tzinfo=None)
        seconds = max(0, int((finish - begin).total_seconds()))
        hours, remainder = divmod(seconds, 3600)
        minutes, seconds = divmod(remainder, 60)
        self.clock.setText(f"{STATES[session['status']]}   {hours:02d}:{minutes:02d}:{seconds:02d}")

    def start(self, session_id):
        dialog = FormDialog(self, "Iniciar asesoría", "Registrar inicio")
        started = DateTimeField(now_text(self.operations))
        dialog.form.addRow("Hora real de inicio", started)
        dialog.save(lambda: self.operations.start_session(session_id, actual_start_at=started.value()))
        if dialog.exec():
            self.refresh()

    def finish(self, session_id):
        session = self.operations.get_session(session_id)
        dialog = FormDialog(self, "Finalizar asesoría", "Registrar cierre")
        ended = DateTimeField(now_text(self.operations))
        academic_notes = notes_field(value(session, "academic_notes"))
        incidents = notes_field(value(session, "incidents"))
        picked = [topic["id"] for topic in self.operations.session_topics(session_id)]
        topics = Checks(entity_options(self.operations.list_topics()), picked, 110)
        dialog.form.addRow("Hora real de finalización", ended)
        dialog.form.addRow("Temas impartidos", topics)
        dialog.form.addRow("Observaciones académicas", academic_notes)
        dialog.form.addRow("Incidencias", incidents)
        dialog.save(lambda: self.operations.finish_session(
            session_id,
            actual_end_at=ended.value(),
            academic_notes=academic_notes.toPlainText().strip(),
            incidents=incidents.toPlainText().strip(),
            topic_ids=topics.values(),
        ))
        if dialog.exec():
            self.refresh()

    def attendance(self):
        session_id = self.sessions.identity()
        student_id = self.participants.identity()
        if session_id is None or student_id is None:
            return
        person = next(
            item for item in self.operations.participants(session_id)
            if item["student_id"] == student_id
        )
        dialog = FormDialog(self, f"Asistencia de {person['name']}")
        available_states = {
            key: label
            for key, label in ATTENDANCE.items()
            if key != "cancelled" or person["attendance"] == "cancelled"
        }
        choices = Choices(status_options(available_states), person["attendance"])
        dialog.form.addRow("Asistencia", choices)
        local = now_text(self.operations)
        arrival = optional_datetime(dialog, "Hora de llegada", person["arrival_at"], local)
        departure = optional_datetime(dialog, "Hora de retiro", person["departure_at"], local)
        dialog.save(lambda: self.operations.set_attendance(
            session_id, student_id, choices.value(), arrival_at=arrival(), departure_at=departure()
        ))
        if dialog.exec():
            self.refresh()

    def extend(self, session_id):
        dialog = FormDialog(self, "Extender asesoría", "Revisar importe")
        rows = [
            row for row in self.operations.participants(session_id)
            if row["confirmed"] and row["attendance"] not in {"absent", "excused", "cancelled"}
        ]
        people = Checks([
            (f"{row['name']} · {money(row['price_cents'])}", row["student_id"])
            for row in rows
        ])
        periods = Choices([("30 minutos", 30), ("60 minutos", 60), ("90 minutos", 90), ("120 minutos", 120)])
        reason = notes_field()
        dialog.form.addRow("Participantes que extienden", people)
        dialog.form.addRow("Tiempo adicional", periods)
        dialog.form.addRow("Motivo", reason)

        def save():
            selected = people.values()
            quote = self.operations.preview_extension(session_id, selected, minutes=periods.value())
            items = [
                f"{person['name']}  {money(person['old_price_cents'])} → "
                f"{money(person['new_price_cents'])}  (+{money(person['extra_cents'])})"
                for person in quote["participants"]
            ]
            items.append(f"Importe adicional total  {money(quote['total_extra_cents'])}")
            if not ask(self, "Autorizar tiempo adicional", "\n".join(items)):
                raise ValueError("Confirma los importes para registrar la extensión.")
            self.retry_conflict(lambda overlap: self.operations.extend_session(
                session_id,
                selected,
                minutes=periods.value(),
                reason=reason.toPlainText().strip(),
                allow_overlap=overlap,
            ))

        dialog.save(save)
        if dialog.exec():
            self.refresh()

    def adjust(self):
        session_id = self.sessions.identity()
        student_id = self.participants.identity()
        if session_id is None or student_id is None:
            return
        row = next(person for person in self.operations.participants(session_id) if person["student_id"] == student_id)
        original = row["price_cents"]
        dialog = FormDialog(self, f"Ajuste para {row['name']}", "Confirmar ajuste")
        action = Choices([
            ("Mantener el importe", "maintain"),
            ("Reducir importe manualmente", "reduce"),
            ("Otro ajuste manual", "manual"),
            ("Generar saldo a favor", "credit"),
            ("Reembolsar un pago", "refund"),
        ])
        revised = MoneyField(original)
        delta = QLabel(money(0))
        reason = notes_field()
        method = Choices(self.payment_methods())
        dialog.form.addRow("Importe actual", QLabel(money(original)))
        dialog.form.addRow("Decisión", action)
        dialog.form.addRow("Nuevo importe (MXN)", revised)
        dialog.form.addRow("Diferencia", delta)
        dialog.form.addRow("Motivo", reason)
        dialog.form.addRow("Método de devolución", method)

        def update():
            revised.setEnabled(action.value() != "maintain")
            if action.value() == "maintain":
                revised.setValue(original / 100)
            delta.setText(money(revised.cents() - original))
            dialog.form.setRowVisible(method, action.value() == "refund")

        action.currentIndexChanged.connect(update)
        revised.valueChanged.connect(update)
        update()
        dialog.save(lambda: self.operations.adjust_participant(
            session_id,
            student_id,
            action.value(),
            revised.cents(),
            reason.toPlainText().strip(),
            refund_method=method.value() if action.value() == "refund" else None,
        ))
        if dialog.exec():
            self.refresh()

    def payments(self, session_id):
        from .finance import FinanceDialog

        FinanceDialog(self.finance, self.operations, session_id, self).exec()
        self.refresh()

    def exercises(self, session_id):
        from .academic import SessionExercisesDialog

        SessionExercisesDialog(self.academic, session_id, self).exec()
