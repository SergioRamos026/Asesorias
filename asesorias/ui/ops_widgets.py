from datetime import date, datetime
from decimal import Decimal

from PySide6.QtCore import QDate, QDateTime, QTime, QTimeZone, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDateEdit,
    QDateTimeEdit,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)


def field_date(value):
    if isinstance(value, QDate):
        return value
    parsed = QDate.fromString(str(value or "")[:10], "yyyy-MM-dd")
    return parsed if parsed.isValid() else QDate.currentDate()


def date_text(value, include_time=False):
    if not value:
        return ""
    if isinstance(value, datetime):
        value = value.isoformat()
    if isinstance(value, date):
        value = value.isoformat()
    text = str(value)
    converted = text[:10].split("-")
    if len(converted) != 3:
        return text
    day = "/".join(reversed(converted))
    return f"{day} {text[11:16]}" if include_time and len(text) >= 16 else day


class DateField(QDateEdit):
    def __init__(self, value=None):
        super().__init__(field_date(value))
        self.setCalendarPopup(True)
        self.setDisplayFormat("dd/MM/yyyy")

    def value(self):
        return self.date().toString("yyyy-MM-dd")


class DateTimeField(QDateTimeEdit):
    def __init__(self, value=None):
        text = str(value or "")
        day = field_date(text)
        clock = QTime.fromString(text[11:19], "HH:mm:ss")
        if not clock.isValid():
            clock = QTime.fromString(text[11:16], "HH:mm")
        if not clock.isValid():
            clock = QTime.currentTime()
        super().__init__()
        # Keep wall time fixed even if the operating system observes different DST rules.
        self.setTimeZone(QTimeZone.utc())
        self.setDateTime(QDateTime(day, clock, QTimeZone.utc()))
        self.setCalendarPopup(True)
        self.setDisplayFormat("dd/MM/yyyy HH:mm")

    def value(self):
        return self.dateTime().toString("yyyy-MM-dd'T'HH:mm:ss")


class MoneyField(QDoubleSpinBox):
    def __init__(self, cents=0):
        super().__init__()
        self.setDecimals(2)
        self.setPrefix("$ ")
        self.setRange(0, 999_999_999)
        self.setValue(cents / 100)
        self.setSingleStep(10)

    def cents(self):
        return int(Decimal(str(self.value())) * 100)


class Choices(QComboBox):
    def __init__(self, options, selected=None):
        super().__init__()
        self.setMinimumContentsLength(10)
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        for label, value in options:
            self.addItem(str(label), value)
        index = self.findData(selected)
        if index >= 0:
            self.setCurrentIndex(index)
        self.currentTextChanged.connect(self.setToolTip)
        self.setToolTip(self.currentText())

    def value(self):
        return self.currentData()


class Checks(QListWidget):
    def __init__(self, options, selected=(), height=128):
        super().__init__()
        enabled = set(selected)
        for label, key in options:
            item = QListWidgetItem(str(label), self)
            item.setData(Qt.ItemDataRole.UserRole, key)
            item.setCheckState(
                Qt.CheckState.Checked if key in enabled else Qt.CheckState.Unchecked
            )
        self.setFixedHeight(height)

    def values(self):
        return [
            self.item(index).data(Qt.ItemDataRole.UserRole)
            for index in range(self.count())
            if self.item(index).checkState() == Qt.CheckState.Checked
        ]

    def choose(self, selected):
        enabled = set(selected)
        for index in range(self.count()):
            item = self.item(index)
            item.setCheckState(
                Qt.CheckState.Checked
                if item.data(Qt.ItemDataRole.UserRole) in enabled
                else Qt.CheckState.Unchecked
            )


class ReadOnlyTable(QTableWidget):
    _identity_role = Qt.ItemDataRole.UserRole + 1

    def __init__(self, headers):
        super().__init__(0, len(headers))
        self.setHorizontalHeaderLabels(headers)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setAlternatingRowColors(True)
        self.setSortingEnabled(True)
        self.verticalHeader().hide()
        self.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.horizontalHeader().setStretchLastSection(True)
        self.horizontalHeader().setMinimumSectionSize(72)
        self.horizontalHeader().setSortIndicator(0, Qt.SortOrder.AscendingOrder)

    def fill(self, rows):
        previous = self.identity()
        self.setSortingEnabled(False)
        self.setRowCount(0)
        for index, (identity, values) in enumerate(rows):
            self.insertRow(index)
            for column, value in enumerate(values):
                item = QTableWidgetItem()
                if isinstance(value, tuple):
                    label, sort_key = value
                    item = SortItem(str(label), sort_key)
                elif isinstance(value, (int, float)):
                    item.setData(Qt.ItemDataRole.DisplayRole, value)
                else:
                    item.setText(str(value or ""))
                item.setData(self._identity_role, identity)
                if len(item.text()) > 24:
                    item.setToolTip(item.text())
                self.setItem(index, column, item)
        self.resizeColumnsToContents()
        for column in range(self.columnCount()):
            if column < self.columnCount() - 1:
                self.setColumnWidth(column, min(self.columnWidth(column), 230))
        self.setSortingEnabled(True)
        if previous is not None:
            for index in range(self.rowCount()):
                if self.item(index, 0).data(self._identity_role) == previous:
                    self.selectRow(index)
                    break

    def identity(self):
        items = self.selectedItems()
        return items[0].data(self._identity_role) if items else None

    def tint_states(self, column, colors):
        for row in range(self.rowCount()):
            item = self.item(row, column)
            if item.text() in colors:
                tone = QColor(colors[item.text()])
                tone.setAlpha(58)
                item.setBackground(tone)


class SortItem(QTableWidgetItem):
    def __init__(self, label, key):
        super().__init__(label)
        self.key = key

    def __lt__(self, other):
        return self.key < other.key if isinstance(other, SortItem) else super().__lt__(other)


class FormDialog(QDialog):
    def __init__(self, parent, title, save_label="Guardar", width=520):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(width, 100)
        self.layout = QVBoxLayout(self)
        self.fields = QWidget()
        self.form = QFormLayout(self.fields)
        self.form.setContentsMargins(2, 2, 6, 2)
        self.form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.scroll = QScrollArea()
        self.scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setWidget(self.fields)
        self.layout.addWidget(self.scroll)
        self.error = QLabel()
        self.error.setObjectName("formError")
        self.error.setStyleSheet("color: #bd4e45;")
        self.error.setWordWrap(True)
        self.error.hide()
        self.layout.addWidget(self.error)
        self.buttons = QDialogButtonBox()
        self.save_button = self.buttons.addButton(save_label, QDialogButtonBox.ButtonRole.AcceptRole)
        self.buttons.addButton("Cancelar", QDialogButtonBox.ButtonRole.RejectRole)
        self.buttons.rejected.connect(self.reject)
        self.layout.addWidget(self.buttons)

    def showEvent(self, event):
        super().showEvent(event)
        available = self.screen().availableGeometry().height()
        desired = self.fields.sizeHint().height() + self.buttons.sizeHint().height() + 55
        self.resize(self.width(), min(desired, available - 70))

    def message(self, text):
        self.error.setText(str(text))
        self.error.setVisible(bool(text))

    def save(self, action):
        def run():
            try:
                action()
            except Exception as exc:
                self.message(exc)
            else:
                self.accept()

        self.save_button.clicked.connect(run)


def notes_field(value="", height=60):
    field = QTextEdit(str(value or ""))
    field.setAcceptRichText(False)
    field.setFixedHeight(height)
    return field


def button(label, action):
    control = QPushButton(label)
    control.clicked.connect(lambda: action())
    return control


def primary_button(label, action):
    control = button(label, action)
    control.setProperty("primary", True)
    return control


def toolbar(*widgets, stretch=True):
    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    for widget in widgets:
        row.addWidget(widget)
    if stretch:
        row.addStretch()
    return row


def ask(parent, title, text):
    return QMessageBox.question(
        parent,
        title,
        text,
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No,
    ) == QMessageBox.StandardButton.Yes


def run_action(parent, action, after=None):
    try:
        result = action()
    except Exception as exc:
        QMessageBox.warning(parent, "Revisa los datos", str(exc))
        return None
    if after:
        after()
    return result
