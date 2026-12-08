"""Exportación de reportes y preparación local de mensajes."""

from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
import sqlite3

from PySide6.QtCore import QDate, Qt
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDateEdit, QDoubleSpinBox, QFileDialog, QFormLayout,
    QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton, QScrollArea,
    QSpinBox, QTabWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from ..rates import DURATIONS
from ..reports import MESSAGE_TYPES, REPORT_TYPES, _duration, display
from .common import make_table, notify


DATE_REPORTS = {"students", "progress", "attendance", "statement", "finance", "cash", "agenda"}
SESSION_MESSAGES = {"confirmation", "reminder", "time_change", "price_change", "cancellation", "reschedule"}
STUDENT_MESSAGES = {"debt", "credit", "academic"}
QUOTE_MESSAGES = {"individual_quote", "group_quote"}
EXPORT_FILTERS = {"PDF": "PDF (*.pdf)", "Excel": "Excel (*.xlsx)", "CSV": "CSV (*.csv)"}
EXTENSIONS = {label: "." + value.split("*.")[1].rstrip(")") for label, value in EXPORT_FILTERS.items()}


class _PreviewItem(QTableWidgetItem):
    def __init__(self, value):
        super().__init__(display(value))
        if value is None:
            self.sort_key = (0, "")
        elif isinstance(value, (int, float, Decimal)):
            self.sort_key = (1, value)
            self.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        elif isinstance(value, (date, datetime)):
            self.sort_key = (2, value.isoformat())
        else:
            self.sort_key = (3, self.text().casefold())
        self.setToolTip(self.text())

    def __lt__(self, other):
        return self.sort_key < other.sort_key


def _options(values):
    combo = QComboBox()
    for key, name in values.items():
        combo.addItem(name, key)
    return combo


def _number(minimum, maximum, initial, suffix=""):
    widget = QSpinBox()
    widget.setRange(minimum, maximum)
    widget.setValue(initial)
    widget.setSuffix(suffix)
    return widget


def _amount(initial):
    widget = QDoubleSpinBox()
    widget.setRange(0, 99_999_999)
    widget.setDecimals(2)
    widget.setValue(initial)
    widget.setPrefix("$ ")
    widget.setSuffix(" MXN")
    return widget


def _dates(current):
    now = QDate(current.year, current.month, current.day)
    start = QDateEdit(now.addMonths(-1))
    end = QDateEdit(now)
    for date in (start, end):
        date.setCalendarPopup(True)
        date.setDisplayFormat("dd/MM/yyyy")
    return start, end


def _set_options(combo, values, empty_label):
    selected = combo.currentData()
    combo.blockSignals(True)
    combo.clear()
    combo.addItem(empty_label, None)
    for key, label in values:
        combo.addItem(label, key)
    index = combo.findData(selected)
    combo.setCurrentIndex(max(0, index))
    combo.blockSignals(False)


def _side_panel():
    panel = QWidget()
    form = QFormLayout(panel)
    form.setContentsMargins(2, 2, 12, 6)
    form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)
    form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
    frame = QScrollArea()
    frame.setWidgetResizable(True)
    frame.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    frame.setMaximumWidth(340)
    frame.setMinimumWidth(230)
    frame.setWidget(panel)
    return frame, form


class ReportesPage(QWidget):
    def __init__(self, reports, parent=None):
        super().__init__(parent)
        self.reports = reports
        self._report_tab = self._configure_reports()
        self._message_tab = self._configure_messages()
        tabs = QTabWidget()
        tabs.addTab(self._report_tab, "Documentos")
        tabs.addTab(self._message_tab, "Mensajes para WhatsApp")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(tabs)
        self.refresh()

    def _configure_reports(self):
        tab = QWidget()
        layout = QHBoxLayout(tab)
        panel, self.report_form = _side_panel()
        layout.addWidget(panel)

        self.report_type = _options(REPORT_TYPES)
        self.use_period = QCheckBox("Limitar por fecha")
        self.start, self.end = _dates(self.reports.db.now())
        self.student = QComboBox()
        self.group = QComboBox()
        self.topic = QComboBox()
        self.method = QComboBox()
        self.modality = QComboBox()
        self.assessment = QComboBox()
        self.variant = QComboBox()
        self.payment = QComboBox()
        self.projection_goal = _amount(317)
        self.projection_hours = _number(1, 168, 8, " h")
        self.projection_sessions = _number(1, 100, 5)
        self.projection_participants = _number(1, 999, 12)
        self.file_format = _options({name: name for name in EXPORT_FILTERS})
        self._export_preference = None
        rows = [
            ("Reporte", self.report_type), ("", self.use_period), ("Desde", self.start), ("Hasta", self.end),
            ("Alumno", self.student), ("Grupo", self.group), ("Tema", self.topic),
            ("Modalidad", self.modality), ("Método de pago", self.method),
            ("Evaluación", self.assessment), ("Versión", self.variant), ("Pago", self.payment),
            ("Meta de ingreso", self.projection_goal), ("Horas disponibles", self.projection_hours),
            ("Máximo de sesiones", self.projection_sessions), ("Máximo de alumnos por grupo", self.projection_participants),
            ("Formato de archivo", self.file_format),
        ]
        for label, widget in rows:
            self.report_form.addRow(label, widget)
        self.use_period.toggled.connect(self._report_rows)
        self.report_type.currentIndexChanged.connect(self._report_rows)
        self.assessment.currentIndexChanged.connect(self._variants)
        self._report_rows()

        output = QWidget()
        box = QVBoxLayout(output)
        box.setContentsMargins(4, 0, 0, 0)
        self.report_status = QLabel("Selecciona un reporte y pulsa Vista previa.")
        self.report_status.setWordWrap(True)
        self.report_status.setTextFormat(Qt.TextFormat.PlainText)
        box.addWidget(self.report_status)
        self.preview_table = make_table([])
        box.addWidget(self.preview_table, 1)
        buttons = QHBoxLayout()
        preview = QPushButton("Vista previa")
        preview.clicked.connect(self._preview)
        export = QPushButton("Exportar")
        export.clicked.connect(self._export_report)
        full_export = QPushButton("Exportar todos los datos")
        full_export.clicked.connect(self._export_all)
        for button in (preview, export, full_export):
            buttons.addWidget(button)
        buttons.addStretch()
        box.addLayout(buttons)
        layout.addWidget(output, 1)
        return tab

    def _configure_messages(self):
        tab = QWidget()
        layout = QHBoxLayout(tab)
        panel, self.message_form = _side_panel()
        layout.addWidget(panel)
        self.message_type = _options(MESSAGE_TYPES)
        self.message_student = QComboBox()
        self.message_session = QComboBox()
        self.message_payment = QComboBox()
        self.message_name = QLineEdit()
        self.message_participants = _number(2, 999, 2)
        self.message_minutes = _options({minutes: _duration(minutes) for minutes in DURATIONS})
        self.message_sessions = _number(1, 10000, 1)
        self.previous_price = _amount(0)
        self.previous_price.setSpecialValueText("Sin indicar")
        self.detail = QPlainTextEdit()
        self.detail.setPlaceholderText("Por ejemplo, el horario anterior o el motivo de cancelación.")
        self.detail.setMaximumHeight(100)
        for label, widget in [
            ("Tipo de mensaje", self.message_type), ("Alumno", self.message_student),
            ("Sesión", self.message_session), ("Pago", self.message_payment), ("Nombre (opcional)", self.message_name),
            ("Participantes", self.message_participants), ("Duración", self.message_minutes),
            ("Número de asesorías", self.message_sessions),
            ("Precio anterior por persona", self.previous_price),
            ("Información adicional", self.detail),
        ]:
            self.message_form.addRow(label, widget)
        self.message_type.currentIndexChanged.connect(self._message_rows)
        self._message_rows()

        output = QWidget()
        box = QVBoxLayout(output)
        box.setContentsMargins(4, 0, 0, 0)
        box.addWidget(QLabel("Genera el mensaje y edítalo antes de copiarlo."))
        self.message_body = QPlainTextEdit()
        self.message_body.setPlaceholderText("El mensaje aparecerá aquí.")
        box.addWidget(self.message_body, 1)
        buttons = QHBoxLayout()
        generate = QPushButton("Generar mensaje")
        generate.clicked.connect(self._generate_message)
        copy = QPushButton("Copiar texto")
        copy.clicked.connect(self._copy)
        buttons.addWidget(generate)
        buttons.addWidget(copy)
        self.message_status = QLabel("")
        buttons.addWidget(self.message_status, 1)
        box.addLayout(buttons)
        layout.addWidget(output, 1)
        return tab

    def refresh(self):
        max_participants = self.reports.db.get_setting("max_group_size", 30)
        self.projection_participants.setMaximum(max_participants)
        for entity, widgets, prompt in (
            ("student", (self.student, self.message_student), "Selecciona un alumno"),
            ("group", (self.group,), "Todos"),
            ("topic", (self.topic,), "Todos"),
            ("assessment", (self.assessment,), "Selecciona una evaluación"),
            ("payment", (self.payment, self.message_payment), "Selecciona un pago"),
            ("session", (self.message_session,), "Selecciona una sesión"),
        ):
            values = self.reports.choices(entity)
            for widget in widgets:
                _set_options(widget, values, prompt)
        methods = self.reports.db.get_setting("payment_methods", [])
        _set_options(self.method, [(method, method) for method in methods], "Todos")
        modalities = self.reports.db.query("SELECT DISTINCT modality FROM sessions WHERE modality != '' ORDER BY modality")
        _set_options(self.modality, [(row["modality"], row["modality"]) for row in modalities], "Todas")
        self._variants()
        preference = self.reports.db.get_setting("export_format", "PDF")
        saved = self.file_format.findData(preference)
        if saved >= 0 and preference != self._export_preference:
            self.file_format.setCurrentIndex(saved)
            self._export_preference = preference

    def _variants(self):
        from ..academic import Academic

        selected = self.variant.currentText()
        self.variant.clear()
        if self.assessment.currentData() is not None:
            variants = Academic(self.reports.db).variants(self.assessment.currentData())
            self.variant.addItems(variants)
            if selected in variants:
                self.variant.setCurrentText(selected)

    def _report_rows(self):
        kind = self.report_type.currentData()
        self.report_form.setRowVisible(self.use_period, kind in DATE_REPORTS)
        for widget in (self.start, self.end):
            self.report_form.setRowVisible(widget, kind in DATE_REPORTS and self.use_period.isChecked())
        self.report_form.setRowVisible(self.student, kind in {"progress", "attendance", "statement", "finance"})
        for widget in (self.group, self.topic, self.method, self.modality):
            self.report_form.setRowVisible(widget, kind == "finance")
        for widget in (self.assessment, self.variant):
            self.report_form.setRowVisible(widget, kind in {"assessment", "solutions"})
        self.report_form.setRowVisible(self.payment, kind == "receipt")
        for widget in (self.projection_goal, self.projection_hours, self.projection_sessions, self.projection_participants):
            self.report_form.setRowVisible(widget, kind == "projection")

    def _message_rows(self):
        kind = self.message_type.currentData()
        self.message_form.setRowVisible(self.message_student, kind in STUDENT_MESSAGES)
        self.message_form.setRowVisible(self.message_session, kind in SESSION_MESSAGES)
        self.message_form.setRowVisible(self.message_payment, kind == "payment")
        self.message_form.setRowVisible(self.message_name, kind in SESSION_MESSAGES or kind in QUOTE_MESSAGES)
        self.message_form.setRowVisible(self.message_participants, kind == "group_quote")
        self.message_form.setRowVisible(self.message_minutes, kind in QUOTE_MESSAGES)
        self.message_form.setRowVisible(self.message_sessions, kind in QUOTE_MESSAGES)
        self.message_form.setRowVisible(self.previous_price, kind == "price_change")
        self.message_form.setRowVisible(self.detail, kind != "rates")

    def _build(self):
        kind = self.report_type.currentData()
        limited = kind in DATE_REPORTS and self.use_period.isChecked()
        return self.reports.build(
            kind, start=self.start.date().toPython() if limited else None,
            end=self.end.date().toPython() if limited else None,
            student_id=self.student.currentData(), group_id=self.group.currentData(),
            topic_id=self.topic.currentData(), modality=self.modality.currentData(), method=self.method.currentData(),
            assessment_id=self.assessment.currentData(), variant=self.variant.currentText(),
            payment_id=self.payment.currentData(), target_cents=round(self.projection_goal.value() * 100),
            available_minutes=self.projection_hours.value() * 60, max_sessions=self.projection_sessions.value(),
            max_participants=self.projection_participants.value(),
        )

    def _preview(self):
        try:
            report = self._build()
            rows = list(report.rows)
            self.preview_table.setSortingEnabled(False)
            self.preview_table.setColumnCount(len(report.columns))
            self.preview_table.setHorizontalHeaderLabels(report.columns)
            self.preview_table.setRowCount(len(rows))
            for row_index, row in enumerate(rows):
                for column_index, value in enumerate(row):
                    self.preview_table.setItem(row_index, column_index, _PreviewItem(value))
            self.preview_table.setSortingEnabled(True)
            self.report_status.setText("\n".join(filter(None, (
                report.title, report.subtitle, f"{len(rows)} registros" if rows else "Sin registros para los filtros seleccionados."
            ))))
            self.preview_table.resizeColumnsToContents()
            for index in range(len(report.columns)):
                self.preview_table.setColumnWidth(index, min(max(self.preview_table.columnWidth(index), 90), 380))
        except (ValueError, sqlite3.Error, OSError) as error:
            notify(self, error)

    def _save_path(self, title, file_type, stem):
        directory = self.reports.db.get_setting("export_directory", "")
        file_name = "".join(character if character.isalnum() else "-" for character in stem.lower()).strip("-")
        initial = str(Path(directory) / (file_name + EXTENSIONS[file_type]))
        file_path, selected_filter = QFileDialog.getSaveFileName(
            self, title, initial, ";;".join(EXPORT_FILTERS.values()), EXPORT_FILTERS[file_type],
        )
        if not file_path:
            return None
        path = Path(file_path)
        if not path.suffix:
            name = next((name for name, value in EXPORT_FILTERS.items() if value == selected_filter), file_type)
            path = path.with_suffix(EXTENSIONS[name])
        return path

    def _export_report(self):
        try:
            report = self._build()
            path = self._save_path("Guardar reporte", self.file_format.currentData(), report.title)
            if path:
                self.reports.write(report, path)
                self.report_status.setText(f"Reporte guardado en {path}")
        except (ValueError, sqlite3.Error, OSError, ImportError, RuntimeError) as error:
            notify(self, error)

    def _export_all(self):
        configured = self.reports.db.get_setting("export_directory", "")
        initial = str(Path(configured) / "datos-asesorias.xlsx")
        name, _ = QFileDialog.getSaveFileName(
            self, "Exportar todos los datos", initial, EXPORT_FILTERS["Excel"],
        )
        if not name:
            return
        path = Path(name)
        if path.suffix.lower() != ".xlsx":
            path = path.with_suffix(".xlsx")
        try:
            self.reports.export_all(path)
            self.report_status.setText(f"Datos exportados a {path}")
        except (ValueError, sqlite3.Error, OSError, ImportError) as error:
            notify(self, error)

    def _generate_message(self):
        try:
            kind = self.message_type.currentData()
            text = self.reports.message(
                kind, student_id=self.message_student.currentData(), session_id=self.message_session.currentData(),
                payment_id=self.message_payment.currentData(), participants=self.message_participants.value(),
                minutes=self.message_minutes.currentData(), student_name=self.message_name.text(),
                sessions=self.message_sessions.value(), previous_price_cents=round(self.previous_price.value() * 100) or None,
                detail=self.detail.toPlainText(),
            )
            self.message_body.setPlainText(text)
            self.message_status.clear()
        except (ValueError, sqlite3.Error, OSError) as error:
            notify(self, error)

    def _copy(self):
        text = self.message_body.toPlainText()
        if text.strip():
            QApplication.clipboard().setText(text)
            self.message_status.setText("Texto copiado.")
        else:
            self.message_status.setText("Genera o escribe un mensaje.")
