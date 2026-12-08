"""PySide6 screens for the dashboard, rates, and planning tools."""

from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
import re

from PySide6.QtCore import QDate, Qt
from PySide6.QtGui import QCursor, QPalette
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QDateEdit, QDialog,
    QDialogButtonBox, QDoubleSpinBox, QFileDialog, QFormLayout, QFrame, QGridLayout,
    QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QPushButton, QScrollArea,
    QSpinBox, QTabWidget, QTableWidget, QTableWidgetItem, QToolTip, QVBoxLayout, QWidget,
)
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure

from ..rates import DURATIONS
from ..reports import Report, write_report


STATUS = {
    "pending": "Pendiente", "confirmed": "Confirmada", "in_progress": "En curso",
    "completed": "Finalizada", "cancelled": "Cancelada", "rescheduled": "Reprogramada",
    "no_show": "Inasistencia",
}
ATTENDANCE = {
    "pending": "Pendiente", "present": "Presente", "late": "Llegó tarde",
    "absent": "Ausente", "excused": "Ausencia justificada", "cancelled": "Cancelada",
}
GOAL_PERIODS = {
    "day": "Diaria", "week": "Semanal", "month": "Mensual", "year": "Anual", "custom": "Personalizada",
}


def _money(cents, decimals=2):
    return f"${Decimal(str(cents)) / 100:,.{decimals}f}"


def _numeric(value, places=2):
    return "—" if value is None else f"{value:,.{places}f}"


def _duration(minutes):
    hours, remaining = divmod(minutes, 60)
    return f"{hours} h {remaining:02d} min" if remaining else f"{hours} h"


def _display_date(value):
    return date.fromisoformat(str(value)).strftime("%d/%m/%Y")


def _display_time(value):
    return datetime.fromisoformat(value).strftime("%d/%m/%Y %H:%M")


def _label(text, role="SectionTitle"):
    label = QLabel(text)
    label.setObjectName(role)
    label.setWordWrap(True)
    return label


def _button(text, callback):
    button = QPushButton(text)
    button.clicked.connect(callback)
    return button


def _choice(items):
    widget = QComboBox()
    for label, value in items:
        widget.addItem(label, value)
    return widget


def _spin(low, high, value):
    widget = QSpinBox()
    widget.setRange(low, high)
    widget.setValue(value)
    return widget


def _money_spin(value=0):
    widget = QDoubleSpinBox()
    widget.setRange(0, 100_000_000)
    widget.setDecimals(2)
    widget.setGroupSeparatorShown(True)
    widget.setPrefix("$ ")
    widget.setSuffix(" MXN")
    widget.setValue(value)
    return widget


def _cents(widget):
    return int(Decimal(str(widget.value())) * 100)


def _date_edit(value):
    widget = QDateEdit(QDate(value.year, value.month, value.day))
    widget.setDisplayFormat("dd/MM/yyyy")
    widget.setCalendarPopup(True)
    return widget


def _scroll(page):
    root = QVBoxLayout(page)
    root.setContentsMargins(0, 0, 0, 0)
    scroll = QScrollArea()
    scroll.setObjectName("AnalyticsScroll")
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    content = QWidget()
    layout = QVBoxLayout(content)
    layout.setContentsMargins(2, 2, 8, 12)
    layout.setSpacing(14)
    scroll.setWidget(content)
    root.addWidget(scroll)
    return layout


class _Cell(QTableWidgetItem):
    def __init__(self, value):
        self.raw = self._sort_value(value)
        super().__init__(str(value if value is not None else "—"))

    @staticmethod
    def _sort_value(value):
        if isinstance(value, str):
            if re.fullmatch(r"\$?-?[\d,]+(?:\.\d+)?(?: %)?", value):
                return Decimal(value.replace("$", "").replace(",", "").removesuffix(" %"))
            if re.match(r"^\d{2}/\d{2}/\d{4}", value):
                day = datetime.strptime(value[:10], "%d/%m/%Y")
                return day, value[10:]
        return value

    def __lt__(self, other):
        if isinstance(other, _Cell):
            if isinstance(self.raw, (int, float, Decimal)) and isinstance(other.raw, (int, float, Decimal)):
                return self.raw < other.raw
            if isinstance(self.raw, tuple) and isinstance(other.raw, tuple):
                return self.raw < other.raw
        return self.text() < other.text()


def _table(headers, height=210):
    table = QTableWidget(0, len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.verticalHeader().hide()
    table.setAlternatingRowColors(True)
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    table.setMinimumHeight(height)
    table.setSortingEnabled(True)
    return table


def _populate(table, rows, ids=()):
    rows = list(rows)
    identifiers = list(ids)
    table.setSortingEnabled(False)
    table.clearContents()
    table.setRowCount(len(rows))
    for row, values in enumerate(rows):
        for column, value in enumerate(values):
            item = _Cell(value)
            if column == 0 and identifiers:
                item.setData(Qt.ItemDataRole.UserRole, identifiers[row])
            table.setItem(row, column, item)
    table.setSortingEnabled(True)


class _Metrics(QWidget):
    def __init__(self, names, columns=3):
        super().__init__()
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(10)
        self.values = {}
        for index, name in enumerate(names):
            card = QFrame()
            card.setFrameShape(QFrame.Shape.StyledPanel)
            card.setObjectName("MetricCard")
            layout = QVBoxLayout(card)
            layout.setSpacing(4)
            layout.addWidget(_label(name, "MetricLabel"))
            value = _label("—", "MetricValue")
            font = value.font()
            font.setBold(True)
            font.setPointSize(max(13, font.pointSize() + 3))
            value.setFont(font)
            layout.addWidget(value)
            self.values[name] = value
            grid.addWidget(card, index // columns, index % columns)

    def update_values(self, values):
        for name, value in values.items():
            self.values[name].setText(str(value))
            self.values[name].setToolTip(str(value))


class _Range(QWidget):
    def __init__(self, today, action, frequency=False):
        super().__init__()
        form = QHBoxLayout(self)
        form.setContentsMargins(0, 0, 0, 0)
        self.start = _date_edit(today.replace(day=1))
        self.end = _date_edit(today)
        self.frequency = _choice((("Día", "day"), ("Semana", "week"), ("Mes", "month")))
        self.frequency.setCurrentIndex(1)
        form.addWidget(QLabel("Desde"))
        form.addWidget(self.start)
        form.addWidget(QLabel("Hasta"))
        form.addWidget(self.end)
        if frequency:
            form.addWidget(QLabel("Agrupar por"))
            form.addWidget(self.frequency)
        form.addWidget(_button("Aplicar", action))
        form.addStretch(1)

    def days(self):
        return self.start.date().toPython(), self.end.date().toPython()


class _Plot(FigureCanvasQTAgg):
    def __init__(self):
        self.figure = Figure(figsize=(7.0, 2.9), layout="constrained")
        super().__init__(self.figure)
        self.setMinimumHeight(250)
        self.labels = []
        self.series = {}
        self.currency = False
        self.mpl_connect("motion_notify_event", self._hover)

    def show_data(self, labels, series, *, currency=False, bars=False):
        self.labels = labels
        self.series = series
        self.currency = currency
        self.figure.clear()
        axis = self.figure.add_subplot()
        palette = self.palette()
        background = palette.color(QPalette.ColorRole.Base).name()
        foreground = palette.color(QPalette.ColorRole.Text).name()
        self.figure.set_facecolor(background)
        axis.set_facecolor(background)
        axis.tick_params(colors=foreground, labelsize=8)
        for side in axis.spines.values():
            side.set_visible(False)
        if not labels:
            axis.text(0.5, 0.5, "Sin registros en el periodo", ha="center", va="center", color=foreground)
            axis.set_axis_off()
        else:
            x = list(range(len(labels)))
            colors = ("#32a893", "#5f91e8", "#dd9257", "#9d76cf", "#c1a145")
            for index, (name, values) in enumerate(series.items()):
                color = colors[index % len(colors)]
                if bars:
                    axis.bar(x, values, label=name, color=color, width=0.65)
                else:
                    axis.plot(x, values, label=name, color=color, linewidth=2, marker="o" if len(x) < 40 else None)
            tick_step = max(1, (len(labels) + 6) // 7)
            shown = x[::tick_step]
            axis.set_xticks(shown, [labels[index] for index in shown], rotation=12, ha="right")
            axis.grid(axis="y", color=foreground, alpha=0.13)
            axis.set_axisbelow(True)
            if currency:
                axis.set_ylabel("MXN", color=foreground)
            if len(series) > 1:
                legend = axis.legend(loc="best", facecolor=background, labelcolor=foreground, framealpha=0.85, fontsize=8)
                legend.get_frame().set_edgecolor(background)
        self.draw_idle()

    def _hover(self, event):
        if event.inaxes is None or event.xdata is None:
            QToolTip.hideText()
            return
        row = round(event.xdata)
        if not 0 <= row < len(self.labels):
            QToolTip.hideText()
            return
        detail = [self.labels[row]]
        for name, values in self.series.items():
            value = values[row]
            if value == value:
                detail.append(f"{name}  {'$' if self.currency else ''}{value:,.2f}")
        QToolTip.showText(QCursor.pos(), "\n".join(detail), self)


class DashboardPage(QWidget):
    def __init__(self, analytics):
        super().__init__()
        self.analytics = analytics
        layout = _scroll(self)
        layout.addWidget(_label("Inicio", "PageTitle"))
        self.period = _Range(analytics.today(), self.refresh)
        layout.addWidget(self.period)
        self.metrics = _Metrics((
            "Cobrado hoy", "Por cobrar en el periodo", "Beneficio neto",
            "Cobrado esta semana", "Cobrado este mes", "Cobrado este año",
            "Gastos del periodo", "Adeudo total", "Saldo a favor total",
            "Alumnos activos", "Atendidos hoy", "Sesiones pendientes",
            "Horas impartidas", "Ingreso por hora", "Respecto al salario por hora",
        ))
        layout.addWidget(self.metrics)
        layout.addWidget(_label("Próximas asesorías"))
        self.upcoming = _table(("Inicio", "Grupo o modalidad", "Alumnos", "Por alumno", "Estado"), 160)
        layout.addWidget(self.upcoming)
        layout.addWidget(_label("Cancelaciones y reprogramaciones del periodo"))
        self.cancelled = _table(("Registrada", "Inicio previsto", "Alumno", "Incidencia"), 160)
        layout.addWidget(self.cancelled)
        layout.addWidget(_label("Metas del periodo"))
        self.goals = _table(("Meta", "Logrado", "Objetivo", "Avance"), 130)
        layout.addWidget(self.goals)
        layout.addStretch()

    def refresh(self):
        try:
            values = self.analytics.dashboard(*self.period.days())
        except ValueError as error:
            QMessageBox.warning(self, "Periodo", str(error))
            return
        period = values["summary"]
        all_finance = self.analytics.finance.summary()
        self.metrics.update_values({
            "Cobrado hoy": _money(values["daily"]["payment_received_cents"]),
            "Por cobrar en el periodo": _money(period["pending_cents"]),
            "Beneficio neto": _money(period["net_profit_cents"]),
            "Cobrado esta semana": _money(values["weekly"]["payment_received_cents"]),
            "Cobrado este mes": _money(values["monthly"]["payment_received_cents"]),
            "Cobrado este año": _money(values["yearly"]["payment_received_cents"]),
            "Gastos del periodo": _money(period["expenses_cents"]),
            "Adeudo total": _money(all_finance["pending_cents"]),
            "Saldo a favor total": _money(all_finance["credit_cents"]),
            "Alumnos activos": values["active_students"],
            "Atendidos hoy": values["attended_today"],
            "Sesiones pendientes": values["pending_sessions"],
            "Horas impartidas": _numeric(values["hours"]),
            "Ingreso por hora": _money(values["hourly"]),
            "Respecto al salario por hora": f"{values['comparison'].multiplier:.2f}×",
        })
        _populate(self.upcoming, (
            (_display_time(row["starts_at"]), row["group_name"] or row["modality"],
             row["participant_count"], _money(row["agreed_price_cents"]), STATUS[row["status"]])
            for row in values["upcoming"]
        ))
        _populate(self.cancelled, (
            (
                _display_time(row["occurred_at"]), _display_time(row["starts_at"]), row["student"],
                "Inasistencia" if row["is_no_show"] else
                "Reprogramación" if row["decision"] == "reschedule" else "Cancelación",
            )
            for row in values["cancellations"]
        ))
        _populate(self.goals, (
            (row["name"], _money(row["actual_cents"]), _money(row["amount_cents"]), f"{row['percent']:.1f} %")
            for row in values["goals"]
        ))


class CalculatorPage(QWidget):
    def __init__(self, analytics):
        super().__init__()
        self.analytics = analytics
        self.estimate = None
        layout = _scroll(self)
        layout.addWidget(_label("Calculadora de tarifas", "PageTitle"))
        form = QFormLayout()
        self.participants = _spin(1, 999, 1)
        self.minutes = _choice((_duration(minutes), minutes) for minutes in DURATIONS)
        self.sessions = _spin(1, 999, 1)
        self.frequency = _spin(1, 99, 1)
        self.weeks = _spin(1, 520, 4)
        self.expenses = _money_spin()
        self.discount = QDoubleSpinBox()
        self.discount.setRange(0, 100)
        self.discount.setSuffix(" %")
        self.goal = _money_spin()
        for caption, field in (
            ("Alumnos confirmados", self.participants), ("Duración", self.minutes),
            ("Número de sesiones cotizadas", self.sessions), ("Frecuencia semanal", self.frequency),
            ("Semanas de proyección", self.weeks), ("Gastos de las sesiones cotizadas", self.expenses),
            ("Descuento por alumno", self.discount), ("Meta económica opcional", self.goal),
        ):
            form.addRow(caption, field)
        layout.addLayout(form)
        actions = QHBoxLayout()
        actions.addWidget(_button("Calcular", self.refresh))
        self.copy = _button("Copiar cotización para WhatsApp", self._copy)
        actions.addWidget(self.copy)
        actions.addStretch()
        layout.addLayout(actions)
        self.metrics = _Metrics((
            "Por alumno por sesión", "Ingreso por sesión", "Ingreso por hora",
            "Total de sesiones cotizadas", "Ingreso semanal", "Ingreso mensual estimado",
            "Proyección del periodo", "Beneficio neto estimado", "Tiempo para la meta",
        ))
        layout.addWidget(self.metrics)
        layout.addWidget(_label("Comparación por hora con el salario anterior"))
        self.comparison = _table((
            "Base", "MXN/h", "Diferencia", "Incremento", "Multiplicador", "Horas para igualar", "Horas ahorradas",
        ), 145)
        layout.addWidget(self.comparison)
        layout.addWidget(_label("Diferencia por sesión en otras modalidades"))
        self.alternatives = _table(("Tamaño", "Duración", "Por alumno", "Total", "Diferencia"), 205)
        layout.addWidget(self.alternatives)
        layout.addStretch()
        for widget in (self.participants, self.sessions, self.frequency, self.weeks, self.expenses, self.discount, self.goal):
            widget.valueChanged.connect(self.refresh)
        self.minutes.currentIndexChanged.connect(self.refresh)

    def refresh(self):
        capacity = int(self.analytics.db.get_setting("max_group_size", 20))
        self.participants.blockSignals(True)
        self.participants.setMaximum(capacity)
        self.participants.blockSignals(False)
        values = self.analytics.estimate(
            self.participants.value(), self.minutes.currentData(), self.sessions.value(),
            self.frequency.value(), self.weeks.value(), _cents(self.expenses), self.discount.value(), _cents(self.goal),
        )
        self.estimate = values
        hours = "—"
        if values.goal_hours is not None:
            hours = f"{values.goal_hours:.2f} h · {values.goal_sessions} sesiones"
        self.metrics.update_values({
            "Por alumno por sesión": _money(values.price_cents),
            "Ingreso por sesión": _money(values.session_cents),
            "Ingreso por hora": _money(values.hourly_cents),
            "Total de sesiones cotizadas": _money(values.total_cents),
            "Ingreso semanal": _money(values.weekly_cents),
            "Ingreso mensual estimado": _money(values.monthly_cents),
            "Proyección del periodo": _money(values.planned_period_cents),
            "Beneficio neto estimado": _money(values.net_cents),
            "Tiempo para la meta": hours,
        })
        _populate(self.comparison, _salary_rows(values.gross_comparison, values.net_comparison))
        _populate(self.alternatives, (
            (size, _duration(minutes), _money(price), _money(total), _money(difference))
            for size, minutes, price, total, difference in self.analytics.alternatives(values)
        ))

    def _copy(self):
        self.refresh()
        item = self.estimate
        name = self.analytics.db.get_setting("system_name", "Asesorias")
        discount = f"\n• Descuento aplicado: {item.discount_percent:g} %" if item.discount_percent else ""
        message = (
            f"*Cotización de asesoría de matemáticas · {name}*\n"
            f"• Participantes: {item.participants}\n"
            f"• Duración por sesión: {_duration(item.minutes)}\n"
            f"• Sesiones cotizadas: {item.sessions}\n"
            f"• Precio por alumno por sesión: {_money(item.price_cents)} MXN"
            f"{discount}\n• Total por sesión: {_money(item.session_cents)} MXN\n"
            f"• Total de la cotización: {_money(item.total_cents)} MXN"
        )
        QApplication.clipboard().setText(message)
        QToolTip.showText(QCursor.pos(), "Cotización copiada", self.copy)


def _salary_rows(gross, net):
    reference = ("Salario anterior", _money(gross.reference_hourly_cents, 3), "—", "—", "1.00×", "—", "—")
    return [reference] + [
        (label, _money(result.hourly_cents), _money(result.difference_cents),
         f"{result.increase_percent:.1f} %", f"{result.multiplier:.2f}×",
         "—" if result.hours_to_match is None else f"{result.hours_to_match:.2f} h",
         "—" if result.hours_saved is None else f"{result.hours_saved:.2f} h")
        for label, result in (("Bruto", gross), ("Neto", net))
    ]


class _GoalDialog(QDialog):
    def __init__(self, analytics, parent, goal=None):
        super().__init__(parent)
        today = analytics.today()
        self.analytics = analytics
        self.goal = goal
        self.setWindowTitle("Editar meta" if goal else "Nueva meta")
        form = QFormLayout(self)
        self.name = QLineEdit(goal["name"] if goal else "")
        self.kind = _choice((text, key) for key, text in GOAL_PERIODS.items())
        self.kind.setCurrentIndex(self.kind.findData(goal["kind"] if goal else "month"))
        self.basis = _choice((("Beneficio neto", "net"), ("Ingreso bruto de servicios", "gross")))
        if goal:
            self.basis.setCurrentIndex(self.basis.findData(goal["basis"]))
        self.amount = _money_spin(goal["amount_cents"] / 100 if goal else 0)
        self.start = _date_edit(goal["start"] if goal else today)
        self.end = _date_edit(goal["end"] if goal else today)
        for name, widget in (
            ("Nombre", self.name), ("Periodo", self.kind), ("Base", self.basis),
            ("Objetivo", self.amount), ("Desde", self.start), ("Hasta", self.end),
        ):
            form.addRow(name, widget)
        self.kind.currentIndexChanged.connect(self._update_dates)
        self._update_dates()
        actions = QDialogButtonBox()
        actions.addButton("Guardar", QDialogButtonBox.ButtonRole.AcceptRole)
        actions.addButton("Cancelar", QDialogButtonBox.ButtonRole.RejectRole)
        actions.accepted.connect(self._save)
        actions.rejected.connect(self.reject)
        form.addRow(actions)

    def _update_dates(self):
        visible = self.kind.currentData() == "custom"
        for widget in (self.start, self.end):
            self.layout().labelForField(widget).setVisible(visible)
            widget.setVisible(visible)

    def _save(self):
        try:
            self.analytics.keep_goal(
                self.name.text(), self.kind.currentData(), _cents(self.amount),
                self.basis.currentData(), self.start.date().toPython(), self.end.date().toPython(),
                self.goal["id"] if self.goal else None,
            )
        except ValueError as error:
            QMessageBox.warning(self, "Meta económica", str(error))
            return
        self.accept()


class AnalyticsPage(QWidget):
    def __init__(self, analytics):
        super().__init__()
        self.analytics = analytics
        self.history = None
        self.goals = []
        self.export_rows = []
        self.export_headers = []
        self.projection = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(_label("Estadísticas y proyecciones", "PageTitle"))
        self.tabs = QTabWidget()
        outer.addWidget(self.tabs)
        self._build_history()
        self._build_goals()
        self._build_projection()
        self.tabs.currentChanged.connect(self._tab_changed)

    def _build_history(self):
        tab = QWidget()
        self.tabs.addTab(tab, "Histórico")
        layout = _scroll(tab)
        self.period = _Range(self.analytics.today(), self.refresh, frequency=True)
        layout.addWidget(self.period)
        self.metrics = _Metrics((
            "Ingreso bruto de servicios", "Dinero recibido", "Beneficio neto",
            "Gastos", "Horas impartidas", "Sesiones finalizadas",
            "Alumnos atendidos", "Sesiones canceladas", "Inasistencias",
        ))
        layout.addWidget(self.metrics)
        actions = QHBoxLayout()
        self.breakdown = _choice((
            ("Ingresos, cobros, gastos y beneficio", "financial"),
            ("Ingresos por modalidad", "modality"),
            ("Rentabilidad por número de participantes", "size"),
            ("Rentabilidad por duración", "duration"),
            ("Asistencia", "attendance"),
            ("Demanda por tema", "topics"),
            ("Demanda por horario", "hours"),
            ("Evolución académica", "academic"),
            ("Comparación salarial", "salary"),
            ("Cumplimiento de metas", "goals"),
        ))
        self.breakdown.currentIndexChanged.connect(self._draw_history)
        actions.addWidget(self.breakdown, 1)
        actions.addWidget(_button("Exportar vista", self._export_history))
        layout.addLayout(actions)
        self.chart = _Plot()
        layout.addWidget(self.chart)
        self.history_table = _table(("Periodo", "Importe"), 235)
        layout.addWidget(self.history_table)
        layout.addStretch()

    def _build_goals(self):
        tab = QWidget()
        self.tabs.addTab(tab, "Metas")
        layout = _scroll(tab)
        toolbar = QHBoxLayout()
        toolbar.addWidget(_button("Nueva meta", lambda: self._edit_goal(False)))
        toolbar.addWidget(_button("Editar", lambda: self._edit_goal(True)))
        toolbar.addWidget(_button("Archivar o reactivar", self._toggle_goal))
        toolbar.addWidget(_button("Simular saldo faltante", self._simulate_goal))
        self.show_archived = QCheckBox("Ver archivadas")
        self.show_archived.toggled.connect(self._refresh_goals)
        toolbar.addWidget(self.show_archived)
        toolbar.addStretch()
        layout.addLayout(toolbar)
        self.goals_table = _table(("Meta", "Periodo", "Base", "Objetivo", "Logrado", "Avance", "Faltante"), 230)
        layout.addWidget(self.goals_table)
        self.goals_table.itemSelectionChanged.connect(self._show_goal)
        self.goal_detail = _label("", "HelpText")
        layout.addWidget(self.goal_detail)
        layout.addStretch()

    def _build_projection(self):
        tab = QWidget()
        self.tabs.addTab(tab, "Simulador")
        layout = _scroll(tab)
        form = QFormLayout()
        self.target = _money_spin(500)
        self.capacity = _spin(1, 999, 8)
        self.available = QDoubleSpinBox()
        self.available.setRange(0.25, 168)
        self.available.setDecimals(2)
        self.available.setSingleStep(0.25)
        self.available.setSuffix(" h")
        self.available.setValue(8)
        self.max_sessions = _spin(1, 40, 6)
        self.demand = _spin(0, 20_000, 0)
        self.demand.setSpecialValueText("Sin límite")
        self.preparation = _spin(0, 120, 0)
        self.preparation.setSuffix(" min")
        self.rest = _spin(0, 120, 0)
        self.rest.setSuffix(" min")
        for label, field in (
            ("Ingreso objetivo", self.target), ("Máximo de alumnos por grupo", self.capacity),
            ("Tiempo total disponible", self.available), ("Número máximo de sesiones", self.max_sessions),
            ("Demanda total (lugares en todas las sesiones)", self.demand),
            ("Preparación por sesión", self.preparation), ("Descanso entre sesiones", self.rest),
        ):
            form.addRow(label, field)
        duration_row = QHBoxLayout()
        self.duration_checks = {}
        for minutes in DURATIONS:
            check = QCheckBox(_duration(minutes))
            check.setChecked(True)
            self.duration_checks[minutes] = check
            duration_row.addWidget(check)
        form.addRow("Duraciones permitidas", duration_row)
        layout.addLayout(form)
        toolbar = QHBoxLayout()
        toolbar.addWidget(_button("Calcular combinación de menor tiempo", self._simulate))
        self.export_projection = _button("Exportar simulación", self._export_projection)
        self.export_projection.setEnabled(False)
        toolbar.addWidget(self.export_projection)
        toolbar.addStretch()
        layout.addLayout(toolbar)
        self.projection_summary = _label("Simulación de ingresos brutos", "HelpText")
        layout.addWidget(self.projection_summary)
        self.simulation_table = _table(("Sesión", "Participantes", "Duración", "Por alumno", "Ingreso"), 230)
        layout.addWidget(self.simulation_table)
        layout.addStretch()

    def refresh(self):
        self.capacity.setMaximum(int(self.analytics.db.get_setting("max_group_size", 20)))
        self._tab_changed(self.tabs.currentIndex())

    def _tab_changed(self, tab):
        if tab == 0:
            try:
                self.history = self.analytics.history(*self.period.days(), self.period.frequency.currentData())
            except ValueError as error:
                QMessageBox.warning(self, "Periodo", str(error))
                return
            summary = self.history["summary"]
            self.metrics.update_values({
                "Ingreso bruto de servicios": _money(summary.get("gross_service_revenue_cents", summary["service_revenue_cents"])),
                "Dinero recibido": _money(summary["payment_received_cents"]),
                "Beneficio neto": _money(summary["net_profit_cents"]),
                "Gastos": _money(summary["expenses_cents"]),
                "Horas impartidas": _numeric(self.history["minutes"] / 60),
                "Sesiones finalizadas": self.history["completed"],
                "Alumnos atendidos": self.history["students"],
                "Sesiones canceladas": self.history["cancelled"],
                "Inasistencias": self.history["no_show"],
            })
            self._draw_history()
        if tab == 1:
            self._refresh_goals()

    def _draw_history(self):
        if self.history is None:
            return
        data = self.history
        view = self.breakdown.currentData()
        currency = False
        bars = view not in ("financial", "academic")
        if view == "financial":
            headers = ("Periodo", "Servicios por hora", "Servicios", "Cobrado", "Gastos", "Neto")
            rows = [
                (
                    start.strftime("%d/%m/%Y") if start == end else f"{start:%d/%m/%Y} – {end:%d/%m/%Y}",
                    Decimal(bucket["hourly_cents"]) / 100,
                    Decimal(bucket.get("gross_service_revenue_cents", bucket["service_revenue_cents"])) / 100,
                    Decimal(bucket["payment_received_cents"]) / 100,
                    Decimal(bucket["expenses_cents"]) / 100, Decimal(bucket["net_profit_cents"]) / 100,
                )
                for start, end, bucket in data["buckets"]
            ]
            indexes = (2, 3, 4, 5)
            currency = True
        elif view in data["groups"]:
            headers = ("Categoría", "Ingreso por servicios", "Gastos vinculados", "Sesiones", "Horas", "Beneficio por hora")
            rows = [
                (
                    _duration(key) if view == "duration" else str(key),
                    Decimal(value[1]) / 100, Decimal(value[3]) / 100, value[0], round(value[2] / 60, 2),
                    Decimal((value[1] - value[3]) * 60) / (Decimal(str(value[2])) * 100) if value[2] else Decimal(0),
                )
                for key, value in sorted(data["groups"][view].items())
            ]
            indexes = (5,) if view != "modality" else (1,)
            currency = True
        elif view == "attendance":
            headers = ("Estado", "Registros", "Alumnos distintos")
            rows = [(ATTENDANCE.get(row["attendance"], row["attendance"]), row["n"], row["students"]) for row in data["attendance"]]
            indexes = (1,)
        elif view == "topics":
            headers = ("Tema", "Sesiones")
            rows = [(row["name"], row["n"]) for row in data["topics"]]
            indexes = (1,)
        elif view == "hours":
            headers = ("Hora programada", "Sesiones")
            rows = [(f"{hour:02d}:00", count) for hour, count in data["hours"]]
            indexes = (1,)
        elif view == "academic":
            headers = ("Fecha", "Tema", "Nivel promedio", "Evaluaciones registradas")
            rows = [
                (_display_date(row["recorded_on"]), row["topic"], round(row["average_level"], 2), row["n"])
                for row in data["academic"]
            ]
            labels = list(dict.fromkeys(row[0] for row in rows))
            topic_levels = {(row[0], row[1]): row[2] for row in rows}
            series = {
                topic: [topic_levels.get((label, topic), float("nan")) for label in labels]
                for topic in dict.fromkeys(row[1] for row in rows)
            }
        elif view == "salary":
            gross = data["gross_comparison"]
            net = data["net_comparison"]
            headers = ("Base", "MXN/h", "Diferencia", "Incremento (%)", "Multiplicador",
                       "Horas para igualar", "Horas ahorradas", "Proyección semanal", "Proyección mensual")
            rows = [
                ("Salario anterior", gross.reference_hourly_cents / 100, Decimal(0), 0, 1,
                 self.analytics.db.get_setting("reference_hours", 8), 0,
                 Decimal(self.analytics.db.get_setting("reference_salary_cents", 31700)) / 20,
                 Decimal(self.analytics.db.get_setting("reference_salary_cents", 31700)) * 5 * 52 / 1200)
            ]
            rows.extend(
                (
                    label, value.hourly_cents / 100, value.difference_cents / 100,
                    float(value.increase_percent), float(value.multiplier),
                    None if value.hours_to_match is None else float(value.hours_to_match),
                    None if value.hours_saved is None else float(value.hours_saved),
                    Decimal(value.weekly_cents) / 100, Decimal(value.monthly_cents) / 100,
                )
                for label, value in (("Bruto", gross), ("Neto", net))
            )
            indexes = (1,)
            currency = True
        else:
            headers = ("Meta", "Avance (%)", "Logrado", "Objetivo", "Faltante")
            rows = [
                (goal["name"], float(goal["percent"]), Decimal(goal["actual_cents"]) / 100,
                 Decimal(goal["amount_cents"]) / 100, Decimal(goal["missing_cents"]) / 100)
                for goal in data["goals"]
            ]
            indexes = (1,)
        if view != "academic":
            labels = [row[0] for row in rows]
            series = {headers[index]: [float(row[index]) for row in rows] for index in indexes}
        display_rows = [tuple(f"${item:,.2f}" if isinstance(item, Decimal) else
                              f"{item:,.2f}" if isinstance(item, float) else item for item in row) for row in rows]
        self.chart.show_data(labels, series, currency=currency, bars=bars)
        self.history_table.setColumnCount(len(headers))
        self.history_table.setHorizontalHeaderLabels(headers)
        self.history_table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.ResizeToContents if len(headers) > 6 else QHeaderView.ResizeMode.Stretch
        )
        _populate(self.history_table, display_rows)
        self.export_rows = rows
        self.export_headers = headers

    def _refresh_goals(self):
        self.goals = self.analytics.goals(include_archived=self.show_archived.isChecked())
        _populate(self.goals_table, (
            (
                row["name"] if row["active"] else f"{row['name']} (archivada)",
                GOAL_PERIODS[row["kind"]], "Neto" if row["basis"] == "net" else "Bruto",
                _money(row["amount_cents"]), _money(row["actual_cents"]), f"{row['percent']:.1f} %",
                _money(row["missing_cents"]),
            )
            for row in self.goals
        ), (row["id"] for row in self.goals))
        self._show_goal()

    def _selected_goal(self):
        item = self.goals_table.item(self.goals_table.currentRow(), 0)
        goal_id = item.data(Qt.ItemDataRole.UserRole) if item else None
        return next((row for row in self.goals if row["id"] == goal_id), None)

    def _show_goal(self):
        goal = self._selected_goal()
        if goal is None:
            self.goal_detail.setText("")
            return
        details = f"{goal['start']:%d/%m/%Y} al {goal['end']:%d/%m/%Y}"
        if goal["estimated_sessions"] is not None:
            details += (
                f" · {_numeric(goal['estimated_hours'])} h estimadas"
                f" · {goal['estimated_sessions']} sesiones"
                f" · {goal['estimated_seats']} lugares aproximados"
            )
        self.goal_detail.setText(details)

    def _edit_goal(self, existing):
        goal = self._selected_goal() if existing else None
        if existing and goal is None:
            QMessageBox.information(self, "Metas", "Selecciona una meta.")
            return
        if _GoalDialog(self.analytics, self, goal).exec() == QDialog.DialogCode.Accepted:
            self._refresh_goals()

    def _toggle_goal(self):
        goal = self._selected_goal()
        if goal is None:
            QMessageBox.information(self, "Metas", "Selecciona una meta.")
            return
        action = "archivar" if goal["active"] else "reactivar"
        if QMessageBox.question(self, "Metas", f"¿Quieres {action} la meta «{goal['name']}»?") == QMessageBox.StandardButton.Yes:
            self.analytics.set_goal_active(goal["id"], not goal["active"])
            self._refresh_goals()

    def _simulate_goal(self):
        goal = self._selected_goal()
        if goal is None or goal["missing_cents"] == 0:
            QMessageBox.information(self, "Metas", "Selecciona una meta con saldo faltante.")
            return
        self.target.setValue(goal["missing_cents"] / 100)
        self.tabs.setCurrentIndex(2)

    def _simulate(self):
        try:
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                self.projection = self.analytics.optimize(
                    _cents(self.target), self.capacity.value(), round(self.available.value() * 60),
                    self.max_sessions.value(), self.demand.value() or None,
                    self.preparation.value(), self.rest.value(),
                    tuple(minutes for minutes, field in self.duration_checks.items() if field.isChecked()),
                )
            finally:
                QApplication.restoreOverrideCursor()
        except ValueError as error:
            QMessageBox.warning(self, "Simulador", str(error))
            return
        result = self.projection
        outcome = "Objetivo alcanzado" if result.reached else "Mayor ingreso viable con los límites actuales"
        self.projection_summary.setText(
            f"{outcome} · {_money(result.total_cents)} MXN de {_money(result.target_cents)} MXN"
            f" · {_duration(result.elapsed_minutes)} en total · {_duration(result.teaching_minutes)} impartidas"
            f" · {result.seats} lugares"
        )
        _populate(self.simulation_table, (
            (index, row.participants, _duration(row.minutes), _money(row.total_cents // row.participants),
             _money(row.total_cents))
            for index, row in enumerate(result.sessions, 1)
        ))
        self.export_projection.setEnabled(bool(result.sessions))

    def _export_history(self):
        if not self.export_rows:
            QMessageBox.information(self, "Exportación", "Selecciona un periodo con datos.")
            return
        start, end = self.period.days()
        report = Report(
            self.breakdown.currentText(), tuple(self.export_headers), self.export_rows,
            f"{start:%d/%m/%Y} al {end:%d/%m/%Y}",
        )
        self._save_report(report, "estadisticas")

    def _export_projection(self):
        result = self.projection
        if result is None:
            return
        rows = [
            (index, row.participants, _duration(row.minutes), Decimal(row.total_cents) / 100)
            for index, row in enumerate(result.sessions, 1)
        ]
        rows.append(("Total", result.seats, _duration(result.elapsed_minutes), Decimal(result.total_cents) / 100))
        report = Report(
            "Simulación de ingresos brutos", ("Sesión", "Participantes", "Duración", "Ingreso"),
            rows, f"Objetivo de {_money(result.target_cents)} MXN",
        )
        self._save_report(report, "simulacion")

    def _save_report(self, report, name):
        filters = "PDF (*.pdf);;Excel (*.xlsx);;CSV (*.csv)"
        file_name, selected = QFileDialog.getSaveFileName(self, "Guardar reporte", f"{name}.pdf", filters)
        if not file_name:
            return
        path = Path(file_name)
        if not path.suffix:
            path = path.with_suffix({"PDF (*.pdf)": ".pdf", "Excel (*.xlsx)": ".xlsx"}.get(selected, ".csv"))
        try:
            write_report(
                report, path, system_name=self.analytics.db.get_setting("system_name", "Asesorias"),
                timezone=self.analytics.db.get_setting("timezone", "America/Hermosillo"),
            )
        except (ValueError, OSError) as error:
            QMessageBox.warning(self, "Exportación", str(error))
            return
        QMessageBox.information(self, "Exportación", f"Reporte guardado en {path}")
