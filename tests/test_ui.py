import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QFormLayout, QPushButton

from asesorias.db import Database
from asesorias.operations import Operations
from asesorias.ui.operations import GroupsPage, StudentsPage


class InterfaceTest(unittest.TestCase):
    def test_main_window_refreshes_all_sections(self):
        root = Path(__file__).resolve().parents[1]
        env = os.environ | {"QT_QPA_PLATFORM": "offscreen"}
        result = subprocess.run(
            [sys.executable, str(root / "main.py"), "--check-startup"],
            cwd=root, env=env, capture_output=True, text=True, errors="replace", timeout=60,
        )
        self.assertEqual(result.returncode, 0, result.stderr)


class DirectoryActionsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        db = Database(Path(directory.name) / "test.sqlite3")
        self.addCleanup(db.close)
        self.operations = Operations(db)

    def submit_name(self, page, button_text, name):
        control = next(
            button for button in page.findChildren(QPushButton) if button.text() == button_text
        )
        result = []

        def submit():
            dialog = self.app.activeModalWidget()
            if dialog is None:
                return
            try:
                name_field = dialog.form.itemAt(0, QFormLayout.ItemRole.FieldRole).widget()
                name_field.setText(name)
                dialog.save_button.click()
                result.append(dialog.error.text())
            finally:
                if dialog.isVisible():
                    dialog.reject()

        QTimer.singleShot(0, submit)
        control.click()
        self.assertEqual(result, [""])

    def test_create_student_from_toolbar_without_email(self):
        page = StudentsPage(self.operations, None, None)
        self.submit_name(page, "Nuevo alumno", "Estudiante de prueba")

        students = self.operations.list_students()
        self.assertEqual([(row["name"], row["email"]) for row in students], [("Estudiante de prueba", "")])

    def test_create_group_from_toolbar(self):
        page = GroupsPage(self.operations)
        self.submit_name(page, "Nuevo grupo", "Grupo de prueba")

        self.assertEqual([row["name"] for row in self.operations.list_groups()], ["Grupo de prueba"])
