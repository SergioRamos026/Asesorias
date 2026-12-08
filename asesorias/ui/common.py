"""Formato de importes, manejo de errores y widgets de tabla compartidos."""

from decimal import Decimal, InvalidOperation

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QMessageBox, QTableWidget, QTableWidgetItem


def money(cents):
    return f"${Decimal(cents) / 100:,.2f}"


def parse_money(value):
    try:
        amount = Decimal(str(value).strip().replace("$", "").replace(",", "").strip())
    except InvalidOperation as exc:
        raise ValueError("Escribe un importe válido en MXN.") from exc
    if not amount.is_finite() or amount != amount.quantize(Decimal("0.01")):
        raise ValueError("Escribe un importe con hasta dos decimales.")
    return int(amount * 100)


def notify(parent, exc):
    QMessageBox.warning(parent, "Asesorias", str(exc))


def make_table(headers):
    table = QTableWidget(0, len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setAlternatingRowColors(True)
    table.verticalHeader().hide()
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
    table.horizontalHeader().setStretchLastSection(True)
    table.setSortingEnabled(True)
    return table


def fill_table(table, rows):
    sorting = table.isSortingEnabled()
    table.setSortingEnabled(False)
    table.setRowCount(0)
    for index, row in enumerate(rows):
        table.insertRow(index)
        for column, value in enumerate(row):
            item = QTableWidgetItem()
            item.setData(Qt.ItemDataRole.DisplayRole, value if value is not None else "")
            table.setItem(index, column, item)
    table.setSortingEnabled(sorting)
