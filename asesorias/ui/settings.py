"""Preferencias operativas, tarifas y administración de los datos locales."""

from datetime import date
from pathlib import Path
from zoneinfo import available_timezones

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout, QGridLayout, QGroupBox,
    QHBoxLayout, QInputDialog, QLabel, QLineEdit, QMessageBox, QPlainTextEdit,
    QPushButton, QScrollArea, QSpinBox, QTabWidget, QVBoxLayout, QWidget,
)

from ..rates import DURATIONS, OFFICIAL, validate_tariff
from ..security import CREDENTIAL_KEY, change_password
from .common import notify


def _button(label, callback, *, primary=False):
    button = QPushButton(label)
    button.setProperty("primary", primary)
    button.clicked.connect(callback)
    return button


def _number(minimum, maximum, suffix="", decimals=None):
    widget = QSpinBox() if decimals is None else QDoubleSpinBox()
    if decimals is not None:
        widget.setDecimals(decimals)
    widget.setRange(minimum, maximum)
    widget.setSuffix(suffix)
    return widget


def _scroll(content):
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setWidget(content)
    return scroll


class SettingsPage(QWidget):
    updated = Signal()

    def __init__(self, db, rates):
        super().__init__()
        self.db = db
        self.rates = rates
        self.controls = {}
        self.tariff_fields = {}
        layout = QVBoxLayout(self)
        title = QLabel("Configuración")
        title.setObjectName("PageTitle")
        layout.addWidget(title)
        tabs = QTabWidget()
        tabs.addTab(_scroll(self.general()), "General")
        tabs.addTab(_scroll(self.tariffs()), "Tarifas")
        tabs.addTab(_scroll(self.data()), "Seguridad y respaldos")
        layout.addWidget(tabs)
        self.refresh()

    def general(self):
        panel = QWidget()
        layout = QVBoxLayout(panel)
        form = QFormLayout()
        for key, label in (
            ("system_name", "Nombre del sistema"),
            ("teacher_name", "Nombre del profesor"),
            ("teacher_contact", "Datos de contacto"),
        ):
            self.controls[key] = QLineEdit()
            form.addRow(label, self.controls[key])

        timezone = QComboBox()
        timezone.setEditable(True)
        timezone.addItems(sorted(available_timezones()))
        appearance = QComboBox()
        appearance.addItems(["Claro", "Oscuro"])
        export_format = QComboBox()
        export_format.addItems(["PDF", "Excel", "CSV"])
        self.controls.update({
            "timezone": timezone, "appearance": appearance, "export_format": export_format,
            "reference_salary_cents": _number(0.01, 1_000_000, " MXN", 2),
            "reference_hours": _number(0.01, 24, " h", 2),
            "cancellation_hours": _number(0, 168, " h"),
            "max_group_size": _number(1, 500),
            "available_hours": QLineEdit(),
            "export_directory": QLineEdit(),
        })
        self.controls["available_hours"].setPlaceholderText("Por ejemplo, lunes a viernes de 15:00 a 20:00")
        for key, label in (
            ("timezone", "Zona horaria"),
            ("appearance", "Apariencia"),
            ("reference_salary_cents", "Salario diario de referencia"),
            ("reference_hours", "Jornada de referencia"),
            ("cancellation_hours", "Anticipación mínima para cancelar"),
            ("max_group_size", "Capacidad máxima por grupo"),
            ("available_hours", "Horario habitual"),
            ("export_format", "Formato de exportación preferido"),
        ):
            form.addRow(label, self.controls[key])
        form.addRow("Carpeta de exportaciones", self._directory("export_directory"))
        layout.addLayout(form)

        for key, label in (
            ("payment_methods", "Métodos de pago"),
            ("expense_categories", "Categorías de gastos"),
            ("mastery_levels", "Niveles de dominio"),
        ):
            text = QPlainTextEdit()
            text.setPlaceholderText("Una opción por línea")
            text.setFixedHeight(100)
            self.controls[key] = text
            form.addRow(label, text)
        layout.addWidget(_button("Guardar preferencias", self.save_general, primary=True))
        layout.addStretch()
        return panel

    def _directory(self, key):
        container = QWidget()
        layout = QHBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        field = self.controls[key]
        layout.addWidget(field)

        def choose():
            directory = QFileDialog.getExistingDirectory(self, "Seleccionar carpeta", field.text())
            if directory:
                field.setText(directory)

        layout.addWidget(_button("Elegir carpeta", choose))
        return container

    def save_general(self):
        try:
            values = {}
            for key, widget in self.controls.items():
                if key.startswith("backup_"):
                    continue
                if isinstance(widget, QComboBox):
                    values[key] = widget.currentText().strip()
                elif isinstance(widget, QPlainTextEdit):
                    entries = list(dict.fromkeys(line.strip() for line in widget.toPlainText().splitlines() if line.strip()))
                    if not entries:
                        raise ValueError("Conserva al menos una opción en cada lista de configuración.")
                    values[key] = entries
                elif isinstance(widget, QLineEdit):
                    values[key] = widget.text().strip()
                else:
                    values[key] = widget.value()
            if not values["system_name"]:
                raise ValueError("Escribe el nombre del sistema.")
            if values["timezone"] not in available_timezones():
                raise ValueError("Selecciona una zona horaria válida.")
            values["reference_salary_cents"] = round(values["reference_salary_cents"] * 100)
            with self.db.transaction():
                for key, value in values.items():
                    self.db.set_setting(key, value)
                self.db.audit("guardar_configuracion", "settings", details=list(values))
            self.updated.emit()
            QMessageBox.information(self, "Configuración", "Preferencias guardadas.")
        except (ValueError, OSError) as exc:
            notify(self, exc)

    def tariffs(self):
        panel = QWidget()
        layout = QVBoxLayout(panel)
        self.active_tariff = QLabel()
        self.active_tariff.setObjectName("SectionTitle")
        layout.addWidget(self.active_tariff)
        hint = QLabel("Importes en pesos enteros por alumno y sesión. Cada cambio crea una versión.")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        grid = QGridLayout()
        grid.addWidget(QLabel("Participantes"), 0, 0)
        for column, minutes in enumerate(DURATIONS, 1):
            grid.addWidget(QLabel(f"{minutes} min"), 0, column)
        for tier in range(1, 7):
            grid.addWidget(QLabel("6 o más" if tier == 6 else str(tier)), tier, 0)
            for column, minutes in enumerate(DURATIONS, 1):
                field = _number(0, 1_000_000, " MXN")
                self.tariff_fields[tier, minutes] = field
                grid.addWidget(field, tier, column)
        layout.addLayout(grid)

        self.description = QLineEdit()
        self.description.setPlaceholderText("Por ejemplo, Tarifas de enero")
        form = QFormLayout()
        form.addRow("Nombre de la nueva versión", self.description)
        self.tariff_history = QComboBox()
        self.tariff_history.activated.connect(self.load_historical_tariff)
        form.addRow("Ver versión anterior", self.tariff_history)
        layout.addLayout(form)
        actions = QHBoxLayout()
        actions.addWidget(_button("Cargar tabla oficial", lambda: self.load_prices(OFFICIAL)))
        actions.addStretch()
        actions.addWidget(_button("Guardar nueva versión", self.save_tariff, primary=True))
        layout.addLayout(actions)
        layout.addStretch()
        return panel

    def load_prices(self, prices):
        for key, field in self.tariff_fields.items():
            field.setValue(prices[key] // 100)

    def load_historical_tariff(self):
        self.load_prices(self.rates.tariff(self.tariff_history.currentData()))

    def save_tariff(self):
        prices = {key: field.value() * 100 for key, field in self.tariff_fields.items()}
        try:
            warnings = validate_tariff(prices)
            if warnings:
                dialog = QMessageBox(QMessageBox.Icon.Warning, "Revisión de tarifas",
                                     "La tabla incumple una o más reglas económicas. ¿Aplicar de todos modos?",
                                     QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, self)
                dialog.setDetailedText("\n".join(warnings))
                dialog.setInformativeText("\n".join(warnings[:3]))
                dialog.setDefaultButton(QMessageBox.StandardButton.No)
                if dialog.exec() != QMessageBox.StandardButton.Yes:
                    return
            self.rates.save(prices, self.description.text(), accept_warnings=bool(warnings))
            self.description.clear()
            self.refresh_tariffs()
            self.updated.emit()
        except ValueError as exc:
            notify(self, exc)

    def data(self):
        panel = QWidget()
        layout = QVBoxLayout(panel)
        access = QGroupBox("Acceso del administrador")
        access_layout = QVBoxLayout(access)
        self.password_status = QLabel()
        access_layout.addWidget(self.password_status)
        access_layout.addWidget(_button("Configurar contraseña local", self.password))
        layout.addWidget(access)

        backups = QGroupBox("Respaldos automáticos")
        form = QFormLayout(backups)
        self.controls["backup_directory"] = QLineEdit()
        frequency = _number(0, 24 * 365, " h")
        frequency.setSpecialValueText("Desactivados")
        self.controls["backup_frequency_hours"] = frequency
        form.addRow("Frecuencia", frequency)
        form.addRow("Carpeta", self._directory("backup_directory"))
        form.addRow(_button("Guardar opciones de respaldo", self.save_backup, primary=True))
        layout.addWidget(backups)

        actions = QGroupBox("Base de datos")
        actions_layout = QVBoxLayout(actions)
        self.database_path = QLabel(str(self.db.path))
        self.database_path.setWordWrap(True)
        actions_layout.addWidget(self.database_path)
        actions_layout.addWidget(_button("Crear respaldo manual", self.backup))
        actions_layout.addWidget(_button("Verificar integridad", self.verify))
        actions_layout.addWidget(_button("Restaurar un respaldo", self.restore))
        layout.addWidget(actions)
        layout.addStretch()
        return panel

    def password(self):
        current = ""
        if self.db.get_setting(CREDENTIAL_KEY):
            current, accepted = QInputDialog.getText(
                self, "Contraseña local", "Contraseña actual", QLineEdit.EchoMode.Password
            )
            if not accepted:
                return
        replacement, accepted = QInputDialog.getText(
            self, "Contraseña local", "Nueva contraseña. Deja vacío para desactivar el bloqueo.",
            QLineEdit.EchoMode.Password,
        )
        if not accepted:
            return
        if replacement:
            confirmation, accepted = QInputDialog.getText(
                self, "Contraseña local", "Repite la contraseña", QLineEdit.EchoMode.Password
            )
            if not accepted:
                return
            if replacement != confirmation:
                notify(self, "Las contraseñas no coinciden.")
                return
        try:
            change_password(self.db, current, replacement)
            self.refresh_password()
        except ValueError as exc:
            notify(self, exc)

    def save_backup(self):
        path = self.controls["backup_directory"].text().strip()
        hours = self.controls["backup_frequency_hours"].value()
        with self.db.transaction():
            self.db.set_setting("backup_directory", path)
            self.db.set_setting("backup_frequency_hours", hours)
            self.db.audit("configurar_respaldos", "settings", details={"frecuencia_horas": hours})
        self.updated.emit()
        QMessageBox.information(self, "Respaldos", "Preferencias guardadas.")

    def backup(self):
        directory = Path(self.db.get_setting("backup_directory") or self.db.path.parent / "respaldos")
        proposed = directory / f"Asesorias-{self.db.now().date().isoformat()}.sqlite3"
        path, _ = QFileDialog.getSaveFileName(self, "Crear respaldo", str(proposed), "Base de datos SQLite (*.sqlite3)")
        if path:
            try:
                target = self.db.backup(path)
                QMessageBox.information(self, "Respaldo creado", str(target))
            except Exception as exc:
                notify(self, exc)

    def verify(self):
        try:
            self.db.verify()
            QMessageBox.information(self, "Integridad de datos", "La verificación de integridad se completó correctamente.")
        except Exception as exc:
            notify(self, exc)

    def restore(self):
        directory = self.db.get_setting("backup_directory") or str(self.db.path.parent)
        path, _ = QFileDialog.getOpenFileName(self, "Abrir respaldo", directory, "Base de datos SQLite (*.sqlite3);;Todos (*)")
        if not path:
            return
        if QMessageBox.question(
            self, "Restaurar respaldo",
            "Se reemplazará la base activa. Se guardará una copia de recuperación y la aplicación se cerrará. ¿Continuar?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No,
        ) != QMessageBox.StandardButton.Yes:
            return
        try:
            recovery = self.db.restore(path)
            QMessageBox.information(self, "Respaldo restaurado", f"Copia previa guardada en\n{recovery}\n\nVuelve a abrir Asesorias.")
            QApplication.quit()
        except Exception as exc:
            notify(self, exc)

    def refresh_tariffs(self):
        versions = self.rates.versions()
        current = versions[0]
        self.active_tariff.setText(f"Versión vigente · {current['description']}")
        self.tariff_history.clear()
        for version in versions:
            display_date = date.fromisoformat(version["created_at"][:10]).strftime("%d/%m/%Y")
            self.tariff_history.addItem(f"{version['description']} · {display_date} · #{version['id']}", version["id"])
        self.load_prices(self.rates.tariff())

    def refresh_password(self):
        self.password_status.setText("Contraseña habilitada." if self.db.get_setting(CREDENTIAL_KEY) else "Contraseña desactivada.")

    def refresh(self):
        for key, widget in self.controls.items():
            value = self.db.get_setting(key)
            if isinstance(widget, QComboBox):
                widget.setCurrentText(value)
            elif isinstance(widget, QPlainTextEdit):
                widget.setPlainText("\n".join(value))
            elif isinstance(widget, QLineEdit):
                widget.setText(value)
            else:
                widget.setValue(value / 100 if key == "reference_salary_cents" else value)
        self.refresh_tariffs()
        self.refresh_password()
