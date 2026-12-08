from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QLabel,
    QLineEdit,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ..reports import Reports
from .common import money
from .operations import STATES, entity_options, formatted_amount, now_text, session_date, value
from .ops_widgets import (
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

CHARGE_STATES = {
    "pending": "Pendiente",
    "partial": "Parcialmente pagado",
    "paid": "Pagado",
    "partially_refunded": "Reembolsado parcialmente",
    "refunded": "Reembolsado totalmente",
}
CHARGE_COLORS = {
    CHARGE_STATES["pending"]: "#dfab37",
    CHARGE_STATES["partial"]: "#3a9ddd",
    CHARGE_STATES["paid"]: "#399d77",
    CHARGE_STATES["partially_refunded"]: "#9b7bd3",
    CHARGE_STATES["refunded"]: "#d97b6d",
}
SUMMARY = [
    ("Ingresos brutos", "gross_service_revenue_cents"),
    ("Servicios impartidos", "service_revenue_cents"),
    ("Dinero recibido", "payment_received_cents"),
    ("Pendiente de cobro", "pending_cents"),
    ("Beneficio neto", "net_profit_cents"),
    ("Gastos", "expenses_cents"),
    ("Reembolsos", "refunds_cents"),
    ("Saldo a favor disponible", "credit_cents"),
    ("Flujo de efectivo", "cash_flow_cents"),
    ("Anticipos recibidos", "advances_received_cents"),
    ("Cargos de cancelación", "penalties_cents"),
]


def replace_choices(combo, choices, selected=None):
    combo.blockSignals(True)
    combo.clear()
    for label, option in choices:
        combo.addItem(str(label), option)
    index = combo.findData(selected)
    if index >= 0:
        combo.setCurrentIndex(index)
    combo.blockSignals(False)
    combo.setToolTip(combo.currentText())


def select_destination(parent, finance, file_name):
    directory = finance.db.get_setting("export_directory", "") or ""
    destination, _ = QFileDialog.getSaveFileName(
        parent, "Guardar comprobante", str(Path(directory) / file_name), "Documento PDF (*.pdf)"
    )
    if destination and not destination.lower().endswith(".pdf"):
        destination += ".pdf"
    return destination


class FinanceLedger(QWidget):
    changed = Signal()

    def __init__(self, finance, operations, *, student_id=None, session_id=None, parent=None):
        super().__init__(parent)
        self.finance = finance
        self.operations = operations
        self.student_id = student_id
        self.session_id = session_id
        self.reports = Reports(finance.db)
        self.layout = QVBoxLayout(self)
        self.layout.setContentsMargins(0, 0, 0, 0)
        self.actions = toolbar(primary_button("Registrar pago o anticipo", self.payment))
        self.actions.insertWidget(1, button("Aplicar saldo a favor", self.credit))
        self.actions.insertWidget(2, button("Registrar reembolso", self.refund))
        if not student_id and not session_id:
            self.actions.insertWidget(3, button("Registrar gasto", self.expense))
        self.layout.addLayout(self.actions)
        self.tabs = QTabWidget()
        self.charges = ReadOnlyTable(
            ["Alumno", "Asesoría", "Estado de la sesión", "Cargo", "Aplicado", "Adeudo", "Estado del cobro"]
        )
        self.journal = ReadOnlyTable(["Fecha", "Movimiento", "Alumno", "Importe", "Método", "Concepto", "Asesoría", "Observaciones"])
        self.tabs.addTab(self.charges, "Cargos y adeudos")
        self.tabs.addTab(self.journal, "Movimientos")
        self.layout.addWidget(self.tabs, 1)
        self.receipt_pdf = button("Comprobante PDF", self.save_receipt)
        self.receipt_text = button("Copiar comprobante para WhatsApp", self.copy_receipt)
        self.layout.addLayout(toolbar(self.receipt_pdf, self.receipt_text))
        self.journal.itemSelectionChanged.connect(self._toggle_receipts)
        self.tabs.currentChanged.connect(self._toggle_receipts)
        self.charges.itemDoubleClicked.connect(lambda: self.payment())
        self.journal.itemDoubleClicked.connect(lambda: self.show_journal_entry())
        self._journal_entries = {}
        self._charges = {}
        self._toggle_receipts()

    def filters(self):
        return {
            key: val
            for key, val in (("student_id", self.student_id), ("session_id", self.session_id))
            if val is not None
        }

    def refresh(self):
        filters = self.filters()
        charges = self.finance.list_charges(**filters)
        entries = self.finance.list_movements(**filters)
        self._charges = {row["id"]: row for row in charges}
        self.charges.fill([
            (
                row["id"],
                (
                    row["student_name"],
                    session_date(row),
                    STATES.get(row["session_status"], row["session_status"]),
                    formatted_amount(row["amount_cents"]),
                    formatted_amount(row["applied_cents"]),
                    formatted_amount(row["pending_cents"]),
                    CHARGE_STATES.get(row["status"], row["status"]),
                ),
            )
            for row in charges
        ])
        self.charges.tint_states(6, CHARGE_COLORS)
        self._journal_entries = {}
        journal_rows = []
        for index, row in enumerate(entries):
            identity = (row["kind"], row["reference_id"], row["occurred_at"], index)
            self._journal_entries[identity] = row
            journal_rows.append((
                identity,
                (
                    session_date(row, "occurred_at"),
                    row["type"],
                    row["student_name"],
                    formatted_amount(row["amount_cents"]),
                    row["method"],
                    row["concept"],
                    row["session_id"],
                    row["notes"],
                ),
            ))
        self.journal.fill(journal_rows)
        self._toggle_receipts()

    def _selected_charge(self):
        if self.tabs.currentWidget() is self.charges:
            return self._charges.get(self.charges.identity())
        return None

    def _selected_journal_record(self):
        if self.tabs.currentWidget() is self.journal:
            return self._journal_entries.get(self.journal.identity())
        return None

    def _toggle_receipts(self):
        entry = self._selected_journal_record()
        enabled = bool(entry and entry["kind"] == "payment")
        self.receipt_pdf.setEnabled(enabled)
        self.receipt_text.setEnabled(enabled)
        self.receipt_text.setText("Copiar comprobante para WhatsApp")

    def refresh_after_save(self):
        self.refresh()
        self.changed.emit()

    def _student_options(self):
        if self.session_id:
            return [
                (row["name"], row["student_id"])
                for row in self.operations.participants(self.session_id)
            ]
        return entity_options(self.operations.list_students())

    def _fund_form(self, dialog, *, charge_required=False, include_cleared=False):
        current = self._selected_charge()
        options = self._student_options()
        if not options:
            raise ValueError("Registra un alumno para continuar.")
        preferred_student = self.student_id
        if not preferred_student and current:
            preferred_student = current["student_id"]
        students = Choices(options, preferred_student)
        students.setEnabled(not self.student_id)
        charges = Choices([])
        dialog.form.addRow("Alumno", students)
        dialog.form.addRow("Cargo de asesoría", charges)

        def set_charges():
            filters = {"student_id": students.value()}
            if self.session_id:
                filters["session_id"] = self.session_id
            rows = [
                row
                for row in self.finance.list_charges(**filters)
                if include_cleared or row["pending_cents"] > 0
            ]
            choices = [
                (
                    f"{date_text(row['starts_at'], True)} · {money(row['pending_cents'])} pendiente",
                    row["id"],
                )
                for row in rows
            ]
            if not charge_required:
                choices.insert(0, ("Sin cargo asociado · saldo a favor", None))
            preferred = current["id"] if current and current["student_id"] == students.value() else None
            if preferred is None and self.session_id and rows:
                preferred = rows[0]["id"]
            replace_choices(charges, choices, preferred)
            charges.currentIndexChanged.emit(charges.currentIndex())

        students.currentIndexChanged.connect(set_charges)
        set_charges()
        return students, charges

    def payment(self):
        run_action(self, self._payment)

    def _payment(self):
        dialog = FormDialog(self, "Registrar pago o anticipo", "Recibir importe")
        students, charges = self._fund_form(dialog, charge_required=bool(self.session_id))
        date = DateTimeField(now_text(self.finance))
        amount = MoneyField()
        method = Choices(self._methods())
        concept = QLineEdit()
        notes = notes_field()
        breakdown = QLabel()
        breakdown.setWordWrap(True)
        dialog.form.addRow("Fecha y hora", date)
        dialog.form.addRow("Importe recibido (MXN)", amount)
        dialog.form.addRow("Método", method)
        dialog.form.addRow("Concepto", concept)
        dialog.form.addRow("Observaciones", notes)
        dialog.form.addRow("Distribución", breakdown)

        def update():
            pending = 0
            if charges.value():
                rows = self.finance.list_charges(student_id=students.value())
                pending = next(
                    (row["pending_cents"] for row in rows if row["id"] == charges.value()), 0
                )
            applied = min(pending, amount.cents())
            advance = amount.cents() - applied
            breakdown.setText(f"Aplicado al cargo  {money(applied)} · Saldo a favor  {money(advance)}")

        charges.currentIndexChanged.connect(update)
        amount.valueChanged.connect(update)
        update()

        def save():
            if self.session_id and charges.value() is None:
                raise ValueError("Selecciona un cargo vigente de la asesoría.")
            self.finance.receive_payment(
                students.value(),
                amount.cents(),
                method.value(),
                charge_id=charges.value(),
                concept=concept.text().strip(),
                notes=notes.toPlainText().strip(),
                occurred_at=date.value(),
            )

        dialog.save(save)
        if dialog.exec():
            self.refresh_after_save()

    def credit(self):
        run_action(self, self._credit)

    def _credit(self):
        dialog = FormDialog(self, "Aplicar saldo a favor", "Aplicar saldo")
        students, charges = self._fund_form(dialog, charge_required=True)
        balance = QLabel()
        amount = MoneyField()
        reason = QLineEdit()
        dialog.form.addRow("Saldo disponible", balance)
        dialog.form.addRow("Importe a aplicar (MXN)", amount)
        dialog.form.addRow("Motivo", reason)

        def update():
            statement = self.finance.statement(students.value())
            available = statement["credit_cents"]
            balance.setText(money(available))
            pending = next(
                (row["pending_cents"] for row in statement["charges"] if row["id"] == charges.value()), 0
            )
            amount.setValue(min(available, pending) / 100)

        charges.currentIndexChanged.connect(update)
        students.currentIndexChanged.connect(update)
        update()

        def save():
            if charges.value() is None:
                raise ValueError("Selecciona un cargo con adeudo.")
            self.finance.apply_credit(students.value(), charges.value(), amount.cents(), reason.text().strip())

        dialog.save(save)
        if dialog.exec():
            self.refresh_after_save()

    def refund(self):
        run_action(self, self._refund)

    def _refund(self):
        dialog = FormDialog(self, "Registrar reembolso", "Confirmar reembolso")
        students, charges = self._fund_form(dialog, charge_required=bool(self.session_id), include_cleared=True)
        date = DateTimeField(now_text(self.finance))
        amount = MoneyField()
        method = Choices(self._methods())
        reason = notes_field()
        reduction = QCheckBox("Reducir también el importe del cargo")
        reduction.setChecked(True)
        dialog.form.addRow("Fecha y hora", date)
        dialog.form.addRow("Importe a devolver (MXN)", amount)
        dialog.form.addRow("Método de devolución", method)
        dialog.form.addRow("Motivo", reason)
        dialog.form.addRow("", reduction)
        charges.currentIndexChanged.connect(lambda: reduction.setEnabled(charges.value() is not None))
        reduction.setEnabled(charges.value() is not None)

        def save():
            if self.session_id and charges.value() is None:
                raise ValueError("Selecciona un cargo de la asesoría.")
            if not ask(self, "Registrar reembolso", f"¿Confirmas la devolución de {money(amount.cents())}?"):
                raise ValueError("Confirma el importe para registrar el reembolso.")
            self.finance.refund(
                students.value(),
                amount.cents(),
                method.value(),
                reason.toPlainText().strip(),
                charge_id=charges.value(),
                reduce_charge=charges.value() is not None and reduction.isChecked(),
                occurred_at=date.value(),
            )

        dialog.save(save)
        if dialog.exec():
            self.refresh_after_save()

    def expense(self):
        dialog = FormDialog(self, "Registrar gasto", "Guardar gasto")
        categories = self.finance.db.get_setting("expense_categories")
        category = Choices([(label, label) for label in categories])
        concepts = QLineEdit()
        date = DateTimeField(now_text(self.finance))
        amount = MoneyField()
        notes = notes_field()
        students = Choices([("Sin alumno", None), *entity_options(self.operations.list_students())])
        sessions = Choices([
            ("Sin asesoría", None),
            *[
                (f"{date_text(row['starts_at'], True)} · {value(row, 'participant_names') or row['id']}", row["id"])
                for row in reversed(self.operations.list_sessions())
            ],
        ])
        dialog.form.addRow("Categoría", category)
        dialog.form.addRow("Concepto", concepts)
        dialog.form.addRow("Fecha y hora", date)
        dialog.form.addRow("Importe (MXN)", amount)
        dialog.form.addRow("Alumno relacionado", students)
        dialog.form.addRow("Asesoría relacionada", sessions)
        dialog.form.addRow("Observaciones", notes)
        dialog.save(lambda: self.finance.record_expense(
            category.value(),
            concepts.text().strip(),
            amount.cents(),
            occurred_at=date.value(),
            notes=notes.toPlainText().strip(),
            student_id=students.value(),
            session_id=sessions.value(),
        ))
        if dialog.exec():
            self.refresh_after_save()

    def _methods(self):
        return [
            (item, item)
            for item in self.finance.db.get_setting("payment_methods")
            if item.casefold() != "saldo a favor"
        ]

    def show_journal_entry(self):
        entry = self._selected_journal_record()
        if entry is None:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(entry["type"])
        layout = QVBoxLayout(dialog)
        content = QLabel("\n".join(filter(None, [
            date_text(entry["occurred_at"], True),
            entry["student_name"],
            money(entry["amount_cents"]),
            entry["method"],
            entry["concept"],
            entry["notes"],
        ])))
        content.setTextFormat(Qt.TextFormat.PlainText)
        content.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        content.setWordWrap(True)
        layout.addWidget(content)
        buttons = QDialogButtonBox()
        if entry["kind"] == "payment":
            pdf = buttons.addButton("Guardar PDF", QDialogButtonBox.ButtonRole.ActionRole)
            pdf.clicked.connect(self.save_receipt)
            copy_button = buttons.addButton("Copiar para WhatsApp", QDialogButtonBox.ButtonRole.ActionRole)
            copy_button.clicked.connect(self.copy_receipt)
        buttons.addButton("Cerrar", QDialogButtonBox.ButtonRole.RejectRole)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        dialog.resize(450, 180)
        dialog.exec()

    def save_receipt(self):
        entry = self._selected_journal_record()
        if not entry or entry["kind"] != "payment":
            return
        payment_id = entry["reference_id"]
        destination = select_destination(self, self.finance, f"Comprobante-{payment_id}.pdf")
        if destination:
            run_action(self, lambda: self.reports.write(self.reports.payment_receipt(payment_id), destination))

    def copy_receipt(self):
        entry = self._selected_journal_record()
        if not entry or entry["kind"] != "payment":
            return
        text = run_action(self, lambda: self.reports.message("payment", payment_id=entry["reference_id"]))
        if text:
            QApplication.clipboard().setText(text)
            self.receipt_text.setText("Comprobante copiado")


class FinancePage(FinanceLedger):
    def __init__(self, finance, operations, parent=None):
        super().__init__(finance, operations, parent=parent)
        local = field_date(now_text(finance))
        self.filter_date = QCheckBox("Filtrar fechas")
        self.filter_date.setChecked(True)
        self.start = DateField(local.addDays(1 - local.day()))
        self.end = DateField(local)
        self.student_filter = Choices([("Todos los alumnos", None)])
        self.group_filter = Choices([("Todos los grupos", None)])
        self.topic_filter = Choices([("Todos los temas", None)])
        self.method_filter = Choices([("Todos los métodos", None)])
        self.modality_filter = Choices([("Todas las modalidades", None)])
        self.layout.insertLayout(1, toolbar(
            self.filter_date,
            self.start,
            self.end,
            self.modality_filter,
            self.method_filter,
        ))
        self.layout.insertLayout(2, toolbar(self.student_filter, self.group_filter, self.topic_filter))
        self.indicators = QGridLayout()
        self.values = {}
        for index, (label, key) in enumerate(SUMMARY):
            card = QFrame()
            card.setObjectName("MetricCard")
            box = QVBoxLayout(card)
            box.setContentsMargins(9, 7, 9, 7)
            name = QLabel(label)
            name.setObjectName("MetricLabel")
            name.setWordWrap(True)
            amount = QLabel()
            amount.setObjectName("MetricValue")
            amount.setStyleSheet("font-size: 17px;")
            box.addWidget(name)
            box.addWidget(amount)
            self.indicators.addWidget(card, index // 6, index % 6)
            self.values[key] = amount
        self.layout.insertLayout(3, self.indicators)
        for combo in (self.student_filter, self.group_filter, self.topic_filter, self.method_filter, self.modality_filter):
            combo.currentIndexChanged.connect(self.refresh)
        self.start.dateChanged.connect(self.refresh)
        self.end.dateChanged.connect(self.refresh)
        self.filter_date.toggled.connect(self._date_changed)
        self.refresh()

    def _date_changed(self, checked):
        self.start.setEnabled(checked)
        self.end.setEnabled(checked)
        self.refresh()

    def filters(self):
        start, end = sorted((self.start.value(), self.end.value())) if self.filter_date.isChecked() else (None, None)
        return {
            "start": start,
            "end": end,
            "student_id": self.student_filter.value(),
            "group_id": self.group_filter.value(),
            "topic_id": self.topic_filter.value(),
            "method": self.method_filter.value(),
            "modality": self.modality_filter.value(),
        }

    def refresh(self):
        modalities = sorted({
            row["modality"]
            for row in self.operations.list_sessions()
            if row["modality"]
        })
        methods = self.finance.db.get_setting("payment_methods")
        for combo, label, options in (
            (self.student_filter, "Todos los alumnos", entity_options(self.operations.list_students())),
            (self.group_filter, "Todos los grupos", entity_options(self.operations.list_groups())),
            (self.topic_filter, "Todos los temas", entity_options(self.operations.list_topics())),
            (self.method_filter, "Todos los métodos", [(method, method) for method in methods]),
            (self.modality_filter, "Todas las modalidades", [(mode, mode) for mode in modalities]),
        ):
            replace_choices(combo, [(label, None), *options], combo.value())
        super().refresh()
        totals = self.finance.summary(**self.filters())
        for key, output in self.values.items():
            output.setText(money(totals.get(key, 0)))


class StatementDialog(QDialog):
    def __init__(self, finance, operations, student_id, parent=None):
        super().__init__(parent)
        student = operations.get_student(student_id)
        self.setWindowTitle(f"Estado de cuenta de {student['name']}")
        self.resize(870, 560)
        layout = QVBoxLayout(self)
        balance = QLabel()
        layout.addWidget(balance)
        ledger = FinanceLedger(finance, operations, student_id=student_id, parent=self)

        def update_balance():
            summary = finance.statement(student_id)
            balance.setText(
                f"Adeudo  {money(summary['pending_cents'])}     ·     "
                f"Saldo a favor  {money(summary['credit_cents'])}"
            )

        update_balance()
        ledger.changed.connect(update_balance)
        ledger.refresh()
        layout.addWidget(ledger, 1)
        close = QDialogButtonBox()
        close.addButton("Cerrar", QDialogButtonBox.ButtonRole.RejectRole)
        close.rejected.connect(self.reject)
        layout.addWidget(close)


class FinanceDialog(QDialog):
    def __init__(self, finance, operations, session_id, parent=None):
        super().__init__(parent)
        session = operations.get_session(session_id)
        self.setWindowTitle(f"Cobros de la asesoría del {date_text(session['starts_at'], True)}")
        self.resize(870, 560)
        layout = QVBoxLayout(self)
        ledger = FinanceLedger(finance, operations, session_id=session_id, parent=self)
        ledger.refresh()
        layout.addWidget(ledger, 1)
        close = QDialogButtonBox()
        close.addButton("Cerrar", QDialogButtonBox.ButtonRole.RejectRole)
        close.rejected.connect(self.reject)
        layout.addWidget(close)
