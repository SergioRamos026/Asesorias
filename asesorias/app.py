"""Punto de inicio de la aplicación gráfica Asesorias."""

import argparse
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory

from PySide6.QtCore import QLibraryInfo, QLocale, QLockFile, QStandardPaths, QTimer, QTranslator
from PySide6.QtWidgets import (
    QApplication, QFrame, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget,
    QMainWindow, QMessageBox, QStackedWidget, QVBoxLayout, QWidget,
)

from .academic import Academic
from .analytics import Analytics
from .db import Database
from .finance import Finance
from .operations import Operations
from .rates import Rates
from .reports import Reports
from .security import CREDENTIAL_KEY, automatic_backup, verify_password
from .ui.academic import AcademicPage, TopicsPage
from .ui.analytics import AnalyticsPage, CalculatorPage, DashboardPage
from .ui.finance import FinancePage
from .ui.operations import AgendaPage, GroupsPage, SessionsPage, StudentsPage
from .ui.reports import ReportesPage
from .ui.settings import SettingsPage
from .ui.theme import apply_theme


class MainWindow(QMainWindow):
    def __init__(self, db):
        super().__init__()
        self.db = db
        rates = Rates(db)
        operations = Operations(db)
        finance = Finance(db)
        academic = Academic(db)
        analytics = Analytics(db, rates, finance)
        reports = Reports(db)

        root = QWidget()
        root.setObjectName("workArea")
        outer = QHBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.setCentralWidget(root)

        navigation = QFrame()
        navigation.setObjectName("SideNav")
        navigation.setFixedWidth(224)
        sidebar = QVBoxLayout(navigation)
        sidebar.setContentsMargins(14, 22, 14, 16)
        sidebar.setSpacing(16)
        self.brand = QLabel()
        self.brand.setWordWrap(True)
        self.brand.setObjectName("Brand")
        sidebar.addWidget(self.brand)

        self.sections = QListWidget()
        self.sections.setObjectName("Sections")
        self.sections.setAccessibleName("Secciones")
        sidebar.addWidget(self.sections, 1)
        self.clock = QLabel()
        self.clock.setObjectName("NavFooter")
        sidebar.addWidget(self.clock)

        self.stack = QStackedWidget()
        self.stack.setContentsMargins(16, 14, 16, 10)
        outer.addWidget(navigation)
        outer.addWidget(self.stack, 1)

        self.configuration = SettingsPage(db, rates)
        self.configuration.updated.connect(self.apply_configuration)
        pages = (
            ("Inicio", DashboardPage(analytics)),
            ("Alumnos", StudentsPage(operations, finance, academic)),
            ("Grupos", GroupsPage(operations)),
            ("Agenda", AgendaPage(operations)),
            ("Sesiones", SessionsPage(operations, finance, academic)),
            ("Temas académicos", TopicsPage(operations)),
            ("Ejercicios y evaluaciones", AcademicPage(academic, operations)),
            ("Finanzas", FinancePage(finance, operations)),
            ("Calculadora de tarifas", CalculatorPage(analytics)),
            ("Estadísticas y proyecciones", AnalyticsPage(analytics)),
            ("Reportes", ReportesPage(reports)),
            ("Configuración", self.configuration),
        )
        for name, page in pages:
            self.sections.addItem(name)
            self.stack.addWidget(page)
        self.sections.currentRowChanged.connect(self.navigate)
        self.sections.setCurrentRow(0)

        self.setMinimumSize(950, 610)
        screen = QApplication.primaryScreen().availableGeometry()
        self.resize(min(1320, screen.width()), min(810, screen.height()))
        self.backup_timer = QTimer(self)
        self.backup_timer.setInterval(60_000)
        self.backup_timer.timeout.connect(self.run_backups)
        self.backup_timer.start()
        QTimer.singleShot(0, self.apply_configuration)

    def navigate(self, index):
        if index < 0:
            return
        self.stack.setCurrentIndex(index)
        page = self.stack.currentWidget()
        try:
            page.refresh()
        except (ValueError, OSError, sqlite3.Error) as exc:
            QMessageBox.warning(self, "No se pudo actualizar la sección", str(exc))

    def run_backups(self):
        self.clock.setText(self.db.now().strftime("%d/%m/%Y  ·  %H:%M"))
        try:
            target = automatic_backup(self.db)
            if target:
                self.statusBar().showMessage(f"Respaldo automático guardado en {target}", 9000)
        except (ValueError, OSError, sqlite3.Error) as exc:
            self.statusBar().showMessage(f"No se pudo guardar el respaldo. {exc}", 30_000)

    def apply_configuration(self):
        name = self.db.get_setting("system_name")
        self.setWindowTitle(name)
        self.brand.setText(name)
        apply_theme(QApplication.instance(), self.db.get_setting("appearance"))
        self.run_backups()


def _unlock(db):
    if not db.get_setting(CREDENTIAL_KEY):
        return True
    while True:
        value, accepted = QInputDialog.getText(
            None, "Acceso del administrador", "Contraseña local", QLineEdit.EchoMode.Password
        )
        if not accepted:
            return False
        if verify_password(db, value):
            return True
        QMessageBox.warning(None, "Acceso del administrador", "Contraseña incorrecta.")


def _check_startup(app):
    with TemporaryDirectory(prefix="asesorias-") as directory:
        db = Database(Path(directory) / "prueba.sqlite3")
        try:
            db.verify()
            window = MainWindow(db)
            window.show()
            app.processEvents()
            for index in range(window.stack.count()):
                window.stack.setCurrentIndex(index)
                window.stack.currentWidget().refresh()
                app.processEvents()
            window.close()
        finally:
            db.close()
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="Administración local de asesorías de matemáticas")
    parser.add_argument("--database", type=Path, help="Usar un archivo SQLite distinto del predeterminado.")
    parser.add_argument("--check-startup", action="store_true", help="Comprobar el inicio con una base de prueba.")
    arguments = parser.parse_args(argv)

    app = QApplication([sys.argv[0]])
    app.setApplicationName("Asesorias")
    app.setStyle("Fusion")
    QLocale.setDefault(QLocale("es_MX"))
    translator = QTranslator(app)
    translations = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
    if translator.load("qtbase_es", translations):
        app.installTranslator(translator)
    if arguments.check_startup:
        return _check_startup(app)

    default_path = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation))
    db_path = (arguments.database or default_path / "asesorias.sqlite3").expanduser().resolve()
    db = None
    lock = None
    try:
        db_path.parent.mkdir(parents=True, exist_ok=True)
        lock = QLockFile(str(db_path.with_suffix(db_path.suffix + ".lock")))
        lock.setStaleLockTime(0)
        if not lock.tryLock(0):
            raise ValueError("Ya hay otra instancia abierta con esta base de datos o la carpeta no permite escritura.")
        db = Database(db_path)
        apply_theme(app, db.get_setting("appearance"))
        if not _unlock(db):
            return 0
        window = MainWindow(db)
        window.show()
        return app.exec()
    except (ValueError, OSError, sqlite3.Error) as exc:
        QMessageBox.critical(None, "No se pudo iniciar Asesorias", str(exc))
        return 1
    finally:
        if db:
            db.close()
        if lock and lock.isLocked():
            lock.unlock()
