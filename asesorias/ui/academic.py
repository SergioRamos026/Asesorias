"""Interfaz para temas, ejercicios, evaluaciones y seguimiento de alumnos."""

from datetime import date
from sqlite3 import Error as DatabaseError

from PySide6.QtCore import QDate, Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDateEdit, QDialog, QDialogButtonBox,
    QDoubleSpinBox, QFileDialog, QFormLayout, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit, QPushButton,
    QScrollArea, QSpinBox, QTabWidget, QTableWidget, QTableWidgetItem, QTreeWidget,
    QTreeWidgetItem, QVBoxLayout, QWidget, QApplication,
)

from ..academic import Academic
from ..math_templates import equivalent_answer

USER_ROLE = Qt.ItemDataRole.UserRole
ERRORS = (ValueError, DatabaseError, OSError)


def _text(widget):
    return widget.toPlainText() if isinstance(widget, QPlainTextEdit) else widget.text()


def _edit(value="", multiline=False):
    if multiline:
        field = QPlainTextEdit(value or "")
        field.setMaximumHeight(88)
        return field
    return QLineEdit(value or "")


def _display_date(value):
    if not value:
        return ""
    try:
        return date.fromisoformat(str(value)[:10]).strftime("%d/%m/%Y")
    except ValueError:
        return str(value)


def _date(value):
    field = QDateEdit(QDate.fromString(str(value)[:10], "yyyy-MM-dd"))
    field.setDisplayFormat("dd/MM/yyyy")
    field.setCalendarPopup(True)
    return field


def _spin(value=0, minimum=0, maximum=1000):
    field = QSpinBox()
    field.setRange(minimum, maximum)
    field.setValue(value)
    return field


def _combo(items, selected=None):
    field = QComboBox()
    for label, data in items:
        field.addItem(label, data)
    index = field.findData(selected)
    if index >= 0:
        field.setCurrentIndex(index)
    return field


def _replace_options(field, items):
    current = field.currentData()
    was_blocked = field.blockSignals(True)
    field.clear()
    for label, key in items:
        field.addItem(label, key)
    index = field.findData(current)
    if index >= 0:
        field.setCurrentIndex(index)
    field.blockSignals(was_blocked)


def _button(text, action):
    button = QPushButton(text)
    button.clicked.connect(action)
    return button


def _table(headers):
    table = QTableWidget(0, len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setAlternatingRowColors(True)
    table.verticalHeader().setVisible(False)
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    table.horizontalHeader().setMaximumSectionSize(460)
    table.horizontalHeader().setStretchLastSection(True)
    return table


def _rows(table, rows):
    previous = _selected_id(table)
    table.setSortingEnabled(False)
    table.setRowCount(len(rows))
    table.clearContents()
    for index, (key, values) in enumerate(rows):
        for column, value in enumerate(values):
            cell = QTableWidgetItem()
            cell.setData(Qt.ItemDataRole.DisplayRole, value if value is not None else "")
            cell.setData(USER_ROLE, key)
            table.setItem(index, column, cell)
        if key == previous:
            table.selectRow(index)
    table.setSortingEnabled(True)


def _selected_id(table):
    item = table.item(table.currentRow(), 0)
    return item.data(USER_ROLE) if item else None


def _topic_options(operations, empty=True):
    topics = operations.list_topics()
    names = {row["id"]: row["name"] for row in topics}
    items = [("Sin tema", None)] if empty else []
    for row in topics:
        parent = names.get(row["parent_id"])
        label = f"{parent} › {row['name']}" if parent else row["name"]
        if not row["active"]:
            label += " (archivado)"
        items.append((label, row["id"]))
    return items


class FormDialog(QDialog):
    def __init__(self, parent, title, width=600, height=530):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(width, height)
        layout = QVBoxLayout(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        contents = QWidget()
        self.form = QFormLayout(contents)
        self.form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        scroll.setWidget(contents)
        layout.addWidget(scroll)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.button(QDialogButtonBox.StandardButton.Save).setText("Guardar")
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Cancelar")
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)

    def submit(self, action):
        def save():
            try:
                action()
            except ERRORS as error:
                QMessageBox.warning(self, "Revisa los datos", str(error))
            else:
                self.accept()

        self.buttons.accepted.connect(save)


class TopicsPage(QWidget):
    def __init__(self, operations, parent=None):
        super().__init__(parent)
        self.operations = operations
        layout = QVBoxLayout(self)
        controls = QHBoxLayout()
        self.search = QLineEdit(placeholderText="Buscar temas académicos")
        self.search.textChanged.connect(self.refresh)
        self.show_archived = QCheckBox("Mostrar archivados")
        self.show_archived.toggled.connect(self.refresh)
        controls.addWidget(self.search, 1)
        controls.addWidget(self.show_archived)
        controls.addWidget(_button("Nuevo tema", self.create))
        controls.addWidget(_button("Editar", self.edit))
        controls.addWidget(_button("Ver ejercicios", self.exercises))
        controls.addWidget(_button("Archivar o reactivar", self.archive))
        layout.addLayout(controls)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Tema", "Dificultad", "Estado"])
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tree.itemDoubleClicked.connect(self.edit)
        self.tree.setSortingEnabled(True)
        self.tree.sortItems(0, Qt.SortOrder.AscendingOrder)
        layout.addWidget(self.tree)
        self.refresh()

    def refresh(self, *args):
        previous = self._selection()
        self.tree.clear()
        topics = {row["id"]: row for row in self.operations.list_topics()}
        search = self.search.text().strip().casefold()
        visible = set()
        for identifier, row in topics.items():
            content = f"{row['name']} {row['description']} {row['difficulty']}".casefold()
            if search in content and (row["active"] or self.show_archived.isChecked()):
                current = identifier
                while current in topics and current not in visible:
                    visible.add(current)
                    current = topics[current]["parent_id"]
        items = {}
        for identifier in visible:
            row = topics[identifier]
            item = QTreeWidgetItem([row["name"], row["difficulty"], "Activo" if row["active"] else "Archivado"])
            item.setData(0, USER_ROLE, identifier)
            item.setToolTip(0, row["description"] or row["name"])
            items[identifier] = item
        for identifier, item in items.items():
            parent = items.get(topics[identifier]["parent_id"])
            if parent:
                parent.addChild(item)
            else:
                self.tree.addTopLevelItem(item)
        self.tree.expandAll()
        if previous in items:
            self.tree.setCurrentItem(items[previous])

    def _selection(self):
        selected = self.tree.currentItem()
        return selected.data(0, USER_ROLE) if selected else None

    def create(self):
        self._form(None)

    def edit(self, *args):
        identifier = self._selection()
        if identifier is not None:
            self._form(identifier)

    def _form(self, identifier):
        record = dict(self.operations.get_topic(identifier)) if identifier else {}
        dialog = FormDialog(self, "Editar tema" if identifier else "Nuevo tema académico")
        parent_id = record.get("parent_id") if identifier else self._selection()
        parents = [(label, key) for label, key in _topic_options(self.operations) if key != identifier or key is None]
        parents[0] = ("Ninguno (tema principal)", None)
        parent = _combo(parents, parent_id)
        fields = {
            "name": ("Nombre", False), "description": ("Descripción", True),
            "difficulty": ("Dificultad", False), "prerequisites": ("Requisitos previos", True),
            "objectives": ("Objetivos de aprendizaje", True), "material": ("Material didáctico", True),
            "teacher_notes": ("Notas del profesor", True),
        }
        widgets = {key: _edit(record.get(key), multiline) for key, (_, multiline) in fields.items()}
        dialog.form.addRow("Tema superior", parent)
        for key, (label, _) in fields.items():
            dialog.form.addRow(label, widgets[key])
        dialog.submit(lambda: self.operations.save_topic(
            identifier, parent_id=parent.currentData(), active=record.get("active", True),
            **{key: _text(widget) for key, widget in widgets.items()},
        ))
        if dialog.exec():
            self.refresh()

    def archive(self):
        identifier = self._selection()
        if identifier is None:
            return
        record = dict(self.operations.get_topic(identifier))
        archive = bool(record["active"])
        verb = "Archivar" if archive else "Reactivar"
        if QMessageBox.question(self, verb, f"¿Deseas {verb.lower()} el tema «{record['name']}»?") != QMessageBox.StandardButton.Yes:
            return
        record.pop("id")
        record["active"] = not archive
        try:
            self.operations.save_topic(identifier, **record)
        except ERRORS as error:
            QMessageBox.warning(self, "Temas académicos", str(error))
        self.refresh()

    def exercises(self):
        identifier = self._selection()
        if identifier is None:
            return
        topic = self.operations.get_topic(identifier)
        exercises = Academic(self.operations.db).list_exercises(topic_id=identifier, active=True)
        if not exercises:
            QMessageBox.information(self, topic["name"], "Este tema aún no tiene ejercicios activos.")
            return
        _show_details(self, f"Ejercicios de {topic['name']}", [
            (f"{index}. {row['statement']}", f"{row['points']} puntos · {row['difficulty'] or 'Sin dificultad indicada'}")
            for index, row in enumerate(exercises, start=1)
        ])


class AcademicPage(QWidget):
    def __init__(self, academic, operations, parent=None):
        super().__init__(parent)
        self.academic = academic
        self.operations = operations
        layout = QVBoxLayout(self)
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs)
        self._bank_tab()
        self._templates_tab()
        self._assessments_tab()
        self.refresh()

    def _tab(self, name):
        page = QWidget()
        self.tabs.addTab(page, name)
        return QVBoxLayout(page)

    def _bank_tab(self):
        layout = self._tab("Banco de ejercicios")
        actions = QHBoxLayout()
        self.search = QLineEdit(placeholderText="Buscar por enunciado o etiquetas")
        self.search.textChanged.connect(self._refresh_bank)
        self.topic_filter = QComboBox()
        self.topic_filter.currentIndexChanged.connect(self._refresh_bank)
        self.difficulty_filter = QComboBox()
        self.difficulty_filter.currentIndexChanged.connect(self._refresh_bank)
        self.archived = QCheckBox("Mostrar archivados")
        self.archived.toggled.connect(self._refresh_bank)
        actions.addWidget(self.search, 1)
        actions.addWidget(self.topic_filter)
        actions.addWidget(self.difficulty_filter)
        actions.addWidget(self.archived)
        layout.addLayout(actions)
        buttons = QHBoxLayout()
        buttons.addWidget(_button("Nuevo ejercicio", lambda: self._exercise_form()))
        buttons.addWidget(_button("Editar", self._edit_selected))
        buttons.addWidget(_button("Archivar o reactivar", self._archive_exercise))
        buttons.addStretch()
        layout.addLayout(buttons)
        self.exercises = _table(["Enunciado", "Tema", "Subtema", "Dificultad", "Puntos", "Estado", "Etiquetas"])
        self.exercises.cellDoubleClicked.connect(self._edit_selected)
        layout.addWidget(self.exercises)

    def _templates_tab(self):
        layout = self._tab("Plantillas")
        actions = QHBoxLayout()
        actions.addWidget(_button("Nueva plantilla", self._new_template))
        actions.addWidget(_button("Editar", self._edit_template))
        actions.addWidget(_button("Generar ejercicio", self._generate))
        actions.addStretch()
        layout.addLayout(actions)
        self.templates = _table(["Plantilla", "Tema", "Dificultad", "Puntos", "Estado"])
        self.templates.cellDoubleClicked.connect(self._edit_template)
        layout.addWidget(self.templates)

    def _assessments_tab(self):
        layout = self._tab("Evaluaciones y práctica")
        actions = QHBoxLayout()
        actions.addWidget(_button("Nueva evaluación", self._new_assessment))
        actions.addWidget(_button("Abrir evaluación", self._open_assessment))
        actions.addStretch()
        layout.addLayout(actions)
        self.assessments = _table(["Título", "Tipo", "Fecha", "Versiones", "Ejercicios por versión"])
        self.assessments.cellDoubleClicked.connect(self._open_assessment)
        layout.addWidget(self.assessments)

    def refresh(self):
        topics = [("Todos los temas", None), *_topic_options(self.operations, empty=False)]
        difficulties = sorted({row["difficulty"] for row in self.academic.list_exercises() if row["difficulty"]})
        _replace_options(self.topic_filter, topics)
        _replace_options(self.difficulty_filter, [("Todas las dificultades", None), *((item, item) for item in difficulties)])
        self._refresh_bank()
        _rows(self.templates, [(row["id"], (row["name"], row["topic"], row["difficulty"], row["points"],
                                            "Activa" if row["active"] else "Archivada"))
                               for row in self.academic.list_templates()])
        _rows(self.assessments, [(row["id"], (row["title"], row["kind"].capitalize(), _display_date(row["created_on"]),
                                              row["variants"], row["exercise_count"]))
                                 for row in self.academic.list_assessments()])

    def _refresh_bank(self, *args):
        exercises = self.academic.list_exercises(self.search.text(), self.topic_filter.currentData(),
                                                 self.difficulty_filter.currentData(),
                                                 None if self.archived.isChecked() else True)
        _rows(self.exercises, [(row["id"], (" ".join(row["statement"].split())[:180], row["topic"], row["subtopic"],
                                            row["difficulty"], row["points"],
                                            "Activo" if row["active"] else "Archivado", row["tags"]))
                               for row in exercises])

    def _edit_selected(self, *args):
        identifier = _selected_id(self.exercises)
        if identifier is not None:
            self._exercise_form(identifier)

    def _archive_exercise(self):
        identifier = _selected_id(self.exercises)
        if identifier is None:
            return
        archived = bool(self.academic.get_exercise(identifier)["active"])
        action = "Archivar" if archived else "Reactivar"
        if QMessageBox.question(self, action, f"¿Deseas {action.lower()} el ejercicio seleccionado?") == QMessageBox.StandardButton.Yes:
            try:
                self.academic.archive_exercise(identifier, archived)
            except ERRORS as error:
                QMessageBox.warning(self, "Ejercicios", str(error))
            self.refresh()

    def _topic_fields(self, form, record):
        options = _topic_options(self.operations)
        topic = _combo(options, record.get("topic_id"))
        subtopic = _combo([( "Sin subtema", None)])
        rows = {row["id"]: row for row in self.operations.list_topics()}

        def subtopics(*args):
            chosen = topic.currentData()
            descendants = set()
            for identifier in rows:
                current = rows[identifier]["parent_id"]
                ancestors = set()
                while current in rows and current not in ancestors:
                    if current == chosen:
                        descendants.add(identifier)
                        break
                    ancestors.add(current)
                    current = rows[current]["parent_id"]
            _replace_options(subtopic, [("Sin subtema", None), *((label, value) for label, value in options if value in descendants)])

        topic.currentIndexChanged.connect(subtopics)
        subtopics()
        subtopic.setCurrentIndex(max(0, subtopic.findData(record.get("subtopic_id"))))
        form.addRow("Tema", topic)
        form.addRow("Subtema", subtopic)
        return topic, subtopic

    def _exercise_form(self, identifier=None, generated=None):
        record = dict(self.academic.get_exercise(identifier)) if identifier else (generated or {})
        if generated:
            title = "Revisar ejercicio generado"
        else:
            title = "Editar ejercicio" if identifier else "Nuevo ejercicio"
        dialog = FormDialog(self, title)
        topic, subtopic = self._topic_fields(dialog.form, record)
        fields = {
            "statement": ("Enunciado", True), "difficulty": ("Dificultad", False),
            "answer": ("Respuesta", True), "procedure": ("Procedimiento", True),
            "tags": ("Etiquetas", False), "notes": ("Observaciones", True),
        }
        widgets = {key: _edit(record.get(key), multiline) for key, (_, multiline) in fields.items()}
        for key, (label, _) in fields.items():
            dialog.form.addRow(label, widgets[key])
        points = _spin(record.get("points", 1), 1)
        dialog.form.addRow("Puntuación", points)
        dialog.submit(lambda: self.academic.save_exercise(
            identifier, topic_id=topic.currentData(), subtopic_id=subtopic.currentData(), points=points.value(),
            template_id=record.get("template_id"), active=record.get("active", True),
            **{key: _text(widget) for key, widget in widgets.items()},
        ))
        if dialog.exec():
            self.refresh()

    def _new_template(self):
        self._template_form(None)

    def _edit_template(self, *args):
        identifier = _selected_id(self.templates)
        if identifier is not None:
            self._template_form(identifier)

    def _template_form(self, identifier):
        record = dict(self.academic.get_template(identifier)) if identifier else {}
        dialog = FormDialog(self, "Editar plantilla" if identifier else "Nueva plantilla de matemáticas")
        help_text = QLabel("Escribe un intervalo entero por línea, por ejemplo «a=-5..5». Usa {a} en el enunciado. "
                           "En la expresión escribe «-b/a» y agrega una restricción como «a != 0». "
                           "Multiplica con * y eleva potencias con ^. Se admiten abs, sqrt, sin, cos, tan, exp y log.")
        help_text.setWordWrap(True)
        dialog.form.addRow(help_text)
        topic, subtopic = self._topic_fields(dialog.form, record)
        fields = {
            "name": ("Nombre", False), "statement_pattern": ("Enunciado parametrizado", True),
            "answer_expression": ("Expresión de respuesta", False), "parameters": ("Intervalos", True),
            "constraints": ("Restricciones", False), "procedure": ("Procedimiento parametrizado", True),
            "difficulty": ("Dificultad", False),
        }
        widgets = {key: _edit(record.get(key), multiline) for key, (_, multiline) in fields.items()}
        for key, (label, _) in fields.items():
            dialog.form.addRow(label, widgets[key])
        points = _spin(record.get("points", 1), 1)
        active = QCheckBox("Plantilla activa")
        active.setChecked(bool(record.get("active", True)))
        dialog.form.addRow("Puntuación", points)
        dialog.form.addRow(active)
        dialog.submit(lambda: self.academic.save_template(
            identifier, topic_id=topic.currentData(), subtopic_id=subtopic.currentData(), points=points.value(),
            active=active.isChecked(), **{key: _text(widget) for key, widget in widgets.items()},
        ))
        if dialog.exec():
            self.refresh()

    def _generate(self):
        identifier = _selected_id(self.templates)
        if identifier is None:
            return
        if not self.academic.get_template(identifier)["active"]:
            QMessageBox.information(self, "Plantillas", "Reactiva la plantilla antes de generar ejercicios.")
            return
        try:
            exercise = self.academic.generate(identifier)
        except ERRORS as error:
            QMessageBox.warning(self, "Plantillas", str(error))
        else:
            self._exercise_form(generated=exercise)

    def _new_assessment(self):
        bank = self.academic.list_exercises(active=True)
        if not bank:
            QMessageBox.information(self, "Evaluaciones", "Agrega ejercicios al banco antes de crear una evaluación.")
            return
        dialog = FormDialog(self, "Crear evaluación o práctica", 690, 600)
        title = _edit()
        kind = _combo([( "Examen", "examen"), ("Lista de práctica", "práctica")])
        instructions = _edit(multiline=True)
        choices = _exercise_checklist(bank)
        search = QLineEdit(placeholderText="Filtrar ejercicios de la selección")
        search.textChanged.connect(lambda value: _filter_list(choices, value))
        randomize = QCheckBox("Elegir y ordenar los ejercicios al azar")
        count = _spin(1, 1, len(bank))
        variants = _spin(1, 1, 26)
        count.setEnabled(False)
        variants.setEnabled(False)
        randomize.toggled.connect(count.setEnabled)
        randomize.toggled.connect(variants.setEnabled)
        dialog.form.addRow("Título", title)
        dialog.form.addRow("Tipo", kind)
        dialog.form.addRow("Instrucciones", instructions)
        dialog.form.addRow("Ejercicios", search)
        dialog.form.addRow(choices)
        dialog.form.addRow(randomize)
        dialog.form.addRow("Ejercicios por versión", count)
        dialog.form.addRow("Cantidad de versiones", variants)
        dialog.submit(lambda: self.academic.create_assessment(
            title=title.text(), kind=kind.currentData(), instructions=instructions.toPlainText(),
            exercise_ids=_checked(choices), count=count.value() if randomize.isChecked() else None,
            variants=variants.value() if randomize.isChecked() else 1, randomize=randomize.isChecked(),
        ))
        if dialog.exec():
            self.refresh()

    def _open_assessment(self, *args):
        identifier = _selected_id(self.assessments)
        if identifier is not None:
            AssessmentDialog(self.academic, self.operations, identifier, self).exec()


def _exercise_checklist(bank, selected=()):
    choices = QListWidget()
    choices.setMinimumHeight(170)
    selected = set(selected)
    for row in bank:
        name = " ".join(row["statement"].split())
        topic = f"{row['topic']} · " if row['topic'] else ""
        item = QListWidgetItem(f"{topic}{name[:160]}", choices)
        item.setToolTip(row["statement"])
        item.setData(USER_ROLE, row["id"])
        item.setCheckState(Qt.CheckState.Checked if row["id"] in selected else Qt.CheckState.Unchecked)
    return choices


def _checked(choices):
    return [choices.item(index).data(USER_ROLE) for index in range(choices.count())
            if choices.item(index).checkState() == Qt.CheckState.Checked]


def _filter_list(choices, value):
    needle = value.strip().casefold()
    for index in range(choices.count()):
        item = choices.item(index)
        item.setHidden(needle not in item.text().casefold())


class SessionExercisesDialog(FormDialog):
    def __init__(self, academic, session_id, parent=None):
        super().__init__(parent, "Ejercicios realizados durante la sesión")
        assigned = academic.session_exercises(session_id)
        bank = {row["id"]: row for row in academic.list_exercises(active=True)}
        bank.update({row["id"]: row for row in assigned})
        choices = _exercise_checklist(bank.values(), [row["id"] for row in assigned])
        search = QLineEdit(placeholderText="Buscar ejercicios")
        search.textChanged.connect(lambda value: _filter_list(choices, value))
        self.form.addRow(search)
        self.form.addRow(choices)
        self.submit(lambda: academic.set_session_exercises(session_id, _checked(choices)))


class AssessmentDialog(QDialog):
    def __init__(self, academic, operations, assessment_id, parent=None):
        super().__init__(parent)
        self.academic = academic
        self.operations = operations
        self.assessment_id = assessment_id
        record = academic.get_assessment(assessment_id)
        self.setWindowTitle(record["title"])
        self.resize(900, 680)
        layout = QVBoxLayout(self)
        if record["instructions"]:
            instructions = QLabel(record["instructions"])
            instructions.setWordWrap(True)
            layout.addWidget(instructions)
        toolbar = QHBoxLayout()
        self.variant = _combo([(f"Versión {value}", value) for value in academic.variants(assessment_id)])
        self.variant.currentIndexChanged.connect(self.refresh)
        toolbar.addWidget(self.variant)
        toolbar.addWidget(_button("Exportar PDF", lambda: self._export(False)))
        toolbar.addWidget(_button("Exportar solucionario", lambda: self._export(True)))
        toolbar.addStretch()
        toolbar.addWidget(_button("Registrar respuestas", self._record))
        layout.addLayout(toolbar)
        tabs = QTabWidget()
        self.exercises = _table(["Número", "Enunciado", "Puntos", "Respuesta"])
        self.exercises.cellDoubleClicked.connect(self._exercise_detail)
        self.results = _table(["Alumno", "Versión", "Fecha", "Puntos", "Puntos posibles", "Observaciones"])
        self.results.cellDoubleClicked.connect(self._result_detail)
        tabs.addTab(self.exercises, "Ejercicios")
        tabs.addTab(self.results, "Calificaciones")
        layout.addWidget(tabs)
        close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close.button(QDialogButtonBox.StandardButton.Close).setText("Cerrar")
        close.rejected.connect(self.reject)
        layout.addWidget(close)
        self.refresh()

    def refresh(self, *args):
        source = self.academic.assessment_exercises(self.assessment_id, self.variant.currentData())
        _rows(self.exercises, [(row["position"], (row["position"], _single_line(row["statement"]),
                                                   row["points"], _single_line(row["answer"]))) for row in source])
        _rows(self.results, [(row["id"], (row["student"], row["variant"], _display_date(row["recorded_on"]),
                                          row["score"], row["total_points"], _single_line(row["notes"])))
                             for row in self.academic.assessment_results(self.assessment_id)])

    def _exercise_detail(self, *args):
        position = _selected_id(self.exercises)
        for row in self.academic.assessment_exercises(self.assessment_id, self.variant.currentData()):
            if row["position"] == position:
                _show_details(self, f"Ejercicio {position}", [
                    ("Enunciado", row["statement"]), ("Respuesta", row["answer"]),
                    ("Procedimiento", row["procedure"]), ("Puntos", str(row["points"])),
                ])

    def _result_detail(self, *args):
        result_id = _selected_id(self.results)
        if result_id is not None:
            _show_result(self, self.academic, result_id)

    def _export(self, solutions):
        from ..reports import Reports

        variant = self.variant.currentData()
        name = "solucionario" if solutions else "evaluacion"
        path, _ = QFileDialog.getSaveFileName(self, "Guardar PDF", f"{name}-{variant}.pdf", "Archivo PDF (*.pdf)")
        if not path:
            return
        if not path.lower().endswith(".pdf"):
            path += ".pdf"
        try:
            reports = Reports(self.academic.db)
            report = reports.build("solutions" if solutions else "assessment", assessment_id=self.assessment_id,
                                   variant=variant)
            reports.write(report, path)
        except ERRORS as error:
            QMessageBox.warning(self, "Exportación", str(error))
        else:
            QMessageBox.information(self, "Exportación", "Se guardó el PDF.")

    def _record(self):
        students = self.operations.list_students(active=True)
        if not students:
            QMessageBox.information(self, "Evaluaciones", "Registra al menos un alumno activo.")
            return
        variant = self.variant.currentData()
        exercises = self.academic.assessment_exercises(self.assessment_id, variant)
        dialog = FormDialog(self, f"Registrar respuestas · Versión {variant}", 780, 650)
        student = _combo([(row["name"], row["id"]) for row in students])
        recorded = _date(self.academic.db.now().date())
        notes = _edit(multiline=True)
        dialog.form.addRow("Alumno", student)
        dialog.form.addRow("Fecha", recorded)
        inputs = {}
        for row in exercises:
            position = row["position"]
            question = QLabel(f"{position}. {row['statement']} ({row['points']} puntos)")
            question.setWordWrap(True)
            dialog.form.addRow(question)
            response = _edit(multiline=True)
            dialog.form.addRow("Respuesta del alumno", response)
            score = QDoubleSpinBox()
            score.setRange(0, row["points"])
            score.setDecimals(2)
            score.setSuffix(f" / {row['points']}")
            grade = QHBoxLayout()
            grade.addWidget(score)
            status = QLabel()
            status.setWordWrap(True)

            def verify(response=response, score=score, status=status, row=row):
                match = equivalent_answer(response.toPlainText(), row["answer"])
                if match is None:
                    status.setText("Revisión manual. Consulta la respuesta y asigna el puntaje.")
                elif match:
                    score.setValue(row["points"])
                    status.setText("Expresión equivalente. Revisa el procedimiento si corresponde.")
                else:
                    status.setText("Las expresiones difieren. Revisa el ejercicio y asigna el puntaje.")

            grade.addWidget(_button("Comprobar expresión", verify))
            dialog.form.addRow("Puntaje otorgado", grade)
            dialog.form.addRow(status)
            expected = QLabel(f"Respuesta esperada: {row['answer'] or 'Consulta el criterio del profesor'}")
            expected.setTextFormat(Qt.TextFormat.PlainText)
            expected.setWordWrap(True)
            dialog.form.addRow(expected)
            inputs[position] = (response, score)
        dialog.form.addRow("Observaciones", notes)
        dialog.submit(lambda: self.academic.record_result(
            assessment_id=self.assessment_id, student_id=student.currentData(), variant=variant,
            recorded_on=recorded.date().toString("yyyy-MM-dd"), notes=notes.toPlainText(),
            responses={position: (answer.toPlainText(), score.value()) for position, (answer, score) in inputs.items()},
        ))
        if dialog.exec():
            self.refresh()


def _single_line(value, limit=130):
    return " ".join((value or "").split())[:limit]


def _show_details(parent, title, details):
    dialog = QDialog(parent)
    dialog.setWindowTitle(title)
    dialog.resize(690, 480)
    layout = QVBoxLayout(dialog)
    text = QPlainTextEdit("\n\n".join(f"{label}\n{value}" for label, value in details if value != ""))
    text.setReadOnly(True)
    layout.addWidget(text)
    close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
    close.button(QDialogButtonBox.StandardButton.Close).setText("Cerrar")
    close.rejected.connect(dialog.reject)
    layout.addWidget(close)
    dialog.exec()


def _show_result(parent, academic, result_id):
    entries = academic.result_answers(result_id)
    if entries:
        _show_details(parent, "Respuestas de la evaluación", [
            (f"Ejercicio {row['position']} · {row['score']:g}/{row['points']} puntos",
             f"{row['statement']}\nRespuesta del alumno: {row['response']}\nRespuesta esperada: {row['answer']}")
            for row in entries
        ])


class StudentProgressDialog(QDialog):
    def __init__(self, academic, operations, student_id, parent=None):
        super().__init__(parent)
        self.academic = academic
        self.operations = operations
        self.student_id = student_id
        self.student = operations.get_student(student_id)
        self.setWindowTitle(f"Historial académico · {self.student['name']}")
        self.resize(930, 710)
        layout = QVBoxLayout(self)
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs)
        self._progress_tab()
        self._assignments_tab()
        self._notes_tab()
        self._results_tab()
        buttons = QHBoxLayout()
        buttons.addWidget(_button("Exportar historial", self._export))
        buttons.addWidget(_button("Copiar resumen para WhatsApp", self._copy))
        buttons.addStretch()
        buttons.addWidget(_button("Cerrar", self.reject))
        layout.addLayout(buttons)
        self.refresh()

    def _tab(self, label):
        page = QWidget()
        self.tabs.addTab(page, label)
        return QVBoxLayout(page)

    def _progress_tab(self):
        layout = self._tab("Progreso por tema")
        controls = QHBoxLayout()
        self.topic = QComboBox()
        self.topic.currentIndexChanged.connect(self._refresh_progress)
        controls.addWidget(self.topic, 1)
        controls.addWidget(_button("Registrar avance", self._add_progress))
        layout.addLayout(controls)
        self.progress_table = _table(["Fecha", "Tema", "Nivel inicial", "Nivel actual", "Asignados", "Correctos", "Incorrectos"])
        self.progress_table.cellDoubleClicked.connect(self._progress_detail)
        layout.addWidget(self.progress_table, 2)
        from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg, NavigationToolbar2QT
        from matplotlib.figure import Figure

        self.figure = Figure(figsize=(7, 2.3), layout="constrained")
        self.chart = FigureCanvasQTAgg(self.figure)
        chart_tools = NavigationToolbar2QT(self.chart, self, coordinates=False)
        for action in chart_tools.actions():
            label = action.text()
            names = {"Home": "Restablecer", "Back": "Atrás", "Forward": "Adelante", "Pan": "Desplazar",
                     "Zoom": "Acercar", "Subplots": "Configurar márgenes", "Customize": "Personalizar",
                     "Save": "Guardar gráfica"}
            if label in names:
                action.setText(names[label])
                action.setToolTip(names[label])
        layout.addWidget(chart_tools)
        layout.addWidget(self.chart, 3)

    def _notes_tab(self):
        layout = self._tab("Notas académicas")
        actions = QHBoxLayout()
        actions.addWidget(_button("Agregar nota", self._add_note))
        actions.addStretch()
        layout.addLayout(actions)
        self.notes_table = _table(["Fecha", "Tema", "Sesión", "Nota"])
        self.notes_table.cellDoubleClicked.connect(self._note_detail)
        layout.addWidget(self.notes_table)

    def _assignments_tab(self):
        layout = self._tab("Práctica individual")
        actions = QHBoxLayout()
        actions.addWidget(_button("Asignar ejercicios", self._assign))
        actions.addWidget(_button("Registrar resultado", self._review_assignment))
        actions.addStretch()
        layout.addLayout(actions)
        self.assignments_table = _table(["Ejercicio", "Fecha de asignación", "Resultado", "Revisión", "Observaciones"])
        self.assignments_table.cellDoubleClicked.connect(self._review_assignment)
        layout.addWidget(self.assignments_table)

    def _results_tab(self):
        layout = self._tab("Evaluaciones")
        self.result_table = _table(["Evaluación", "Versión", "Fecha", "Puntos", "Puntos posibles", "Observaciones"])
        self.result_table.cellDoubleClicked.connect(self._result_detail)
        layout.addWidget(self.result_table)

    def refresh(self):
        options = [("Todos los temas", None), *_topic_options(self.operations, empty=False)]
        _replace_options(self.topic, options)
        self._refresh_progress()
        _rows(self.notes_table, [(row["id"], (_display_date(row["recorded_on"]), row["topic"], row["session_id"],
                                               _single_line(row["text"]))) for row in self.academic.notes(self.student_id)])
        _rows(self.result_table, [(row["id"], (row["title"], row["variant"], _display_date(row["recorded_on"]),
                                                 row["score"], row["total_points"], _single_line(row["notes"])))
                                  for row in self.academic.student_results(self.student_id)])
        _rows(self.assignments_table, [(row["id"], (_single_line(row["statement"]), _display_date(row["assigned_on"]),
                                                     row["outcome"], _display_date(row["reviewed_on"]),
                                                     _single_line(row["notes"])))
                                       for row in self.academic.assignments(self.student_id)])

    def _assign(self):
        bank = self.academic.list_exercises(active=True)
        if not bank:
            QMessageBox.information(self, "Práctica", "Agrega ejercicios activos al banco antes de asignarlos.")
            return
        dialog = FormDialog(self, "Asignar ejercicios al alumno")
        assigned = _date(self.academic.db.now().date())
        choices = _exercise_checklist(bank)
        search = QLineEdit(placeholderText="Buscar ejercicios")
        search.textChanged.connect(lambda value: _filter_list(choices, value))
        dialog.form.addRow("Fecha de asignación", assigned)
        dialog.form.addRow(search)
        dialog.form.addRow(choices)
        dialog.submit(lambda: self.academic.assign_exercises(
            self.student_id, _checked(choices), assigned.date().toString("yyyy-MM-dd"),
        ))
        if dialog.exec():
            self.refresh()

    def _review_assignment(self, *args):
        identifier = _selected_id(self.assignments_table)
        row = next((row for row in self.academic.assignments(self.student_id) if row["id"] == identifier), None)
        if row is None:
            return
        dialog = FormDialog(self, "Revisar ejercicio asignado", 660, 500)
        statement = QLabel(row["statement"])
        statement.setTextFormat(Qt.TextFormat.PlainText)
        statement.setWordWrap(True)
        answer = QLabel(row["answer"] or "Revisa con el criterio del profesor.")
        answer.setTextFormat(Qt.TextFormat.PlainText)
        answer.setWordWrap(True)
        reviewed = _date(row["reviewed_on"] or self.academic.db.now().date())
        outcome = _combo([(value, value) for value in ("Asignado", "Correcto", "Incorrecto")], row["outcome"])
        notes = _edit(row["notes"], multiline=True)
        dialog.form.addRow("Enunciado", statement)
        dialog.form.addRow("Respuesta esperada", answer)
        dialog.form.addRow("Resultado", outcome)
        dialog.form.addRow("Fecha de revisión", reviewed)
        dialog.form.addRow("Observaciones", notes)
        dialog.submit(lambda: self.academic.review_assignment(
            identifier, outcome.currentData(), reviewed.date().toString("yyyy-MM-dd"), _text(notes),
        ))
        if dialog.exec():
            self.refresh()

    def _refresh_progress(self, *args):
        progress = self.academic.progress(self.student_id, self.topic.currentData())
        _rows(self.progress_table, [(row["id"], (_display_date(row["recorded_on"]), row["topic"],
                                                  row["initial_level"], row["current_level"], row["assigned"],
                                                  row["correct"], row["incorrect"])) for row in progress])
        self.figure.clear()
        axis = self.figure.add_subplot(111)
        palette = self.palette()
        from PySide6.QtGui import QPalette
        background = palette.color(QPalette.ColorRole.Base).name()
        foreground = palette.color(QPalette.ColorRole.Text).name()
        self.figure.set_facecolor(background)
        axis.set_facecolor(background)
        if not progress:
            axis.text(0.5, 0.5, "Todavía no hay avances registrados para esta selección.", ha="center", va="center",
                      color=foreground, transform=axis.transAxes)
            axis.set_axis_off()
        else:
            from matplotlib.dates import AutoDateLocator, DateFormatter

            topics = {}
            observed = {}
            for row in reversed(progress):
                topics.setdefault(row["topic_id"], []).append(row)
                observed.setdefault(row["level_index"], set()).add(row["current_level"])
            order = sorted(observed)
            for values in topics.values():
                axis.plot([date.fromisoformat(row["recorded_on"]) for row in values],
                          [row["level_index"] for row in values], marker="o", label=values[0]["topic"])
            axis.xaxis.set_major_locator(AutoDateLocator(minticks=2, maxticks=6))
            axis.xaxis.set_major_formatter(DateFormatter("%d/%m/%Y"))
            axis.set_yticks(order, [" / ".join(sorted(observed[index])) for index in order])
            axis.tick_params(colors=foreground)
            for spine in axis.spines.values():
                spine.set_color(foreground)
            axis.grid(axis="y", alpha=0.25)
            if len(topics) > 1:
                axis.legend(loc="best", labelcolor=foreground, facecolor=background)
        self.chart.draw_idle()

    def _add_progress(self):
        options = [(label, identifier) for label, identifier in _topic_options(self.operations, empty=False)]
        if not options:
            QMessageBox.information(self, "Progreso", "Crea un tema académico antes de registrar el avance.")
            return
        dialog = FormDialog(self, "Registrar avance académico", 650, 640)
        topic = _combo(options, self.topic.currentData())
        levels = [(label, label) for label in self.academic.mastery_levels()]
        initial, current = _combo(levels), _combo(levels)
        start_options = self.academic.progress(self.student_id, topic.currentData())
        if start_options:
            initial.setCurrentIndex(max(0, initial.findData(start_options[-1]["initial_level"])))
            current.setCurrentIndex(max(0, current.findData(start_options[0]["current_level"])))
        recorded = _date(self.academic.db.now().date())
        counts = {key: _spin(maximum=100000) for key in ("assigned", "correct", "incorrect")}
        text_fields = {
            "difficulties": "Dificultades", "mistakes": "Errores frecuentes", "strengths": "Fortalezas",
            "recommendations": "Recomendaciones", "objectives": "Objetivos", "notes": "Observaciones del profesor",
        }
        texts = {key: _edit(multiline=True) for key in text_fields}
        dialog.form.addRow("Tema", topic)
        dialog.form.addRow("Fecha", recorded)
        dialog.form.addRow("Nivel inicial", initial)
        dialog.form.addRow("Nivel actual", current)
        for key, label in (("assigned", "Ejercicios asignados"), ("correct", "Ejercicios correctos"),
                           ("incorrect", "Ejercicios incorrectos")):
            dialog.form.addRow(label, counts[key])
        for key, label in text_fields.items():
            dialog.form.addRow(label, texts[key])
        dialog.submit(lambda: self.academic.record_progress(
            student_id=self.student_id, topic_id=topic.currentData(), initial_level=initial.currentData(),
            current_level=current.currentData(), recorded_on=recorded.date().toString("yyyy-MM-dd"),
            **{key: value.value() for key, value in counts.items()}, **{key: _text(value) for key, value in texts.items()},
        ))
        if dialog.exec():
            self.refresh()

    def _progress_detail(self, *args):
        identifier = _selected_id(self.progress_table)
        labels = {
            "difficulties": "Dificultades", "mistakes": "Errores frecuentes", "strengths": "Fortalezas",
            "recommendations": "Recomendaciones", "objectives": "Objetivos", "notes": "Observaciones del profesor",
        }
        for row in self.academic.progress(self.student_id, self.topic.currentData()):
            if row["id"] == identifier:
                _show_details(self, row["topic"], [("Fecha", _display_date(row["recorded_on"])),
                              ("Nivel de dominio", f"{row['initial_level']} → {row['current_level']}"),
                              *((label, row[key]) for key, label in labels.items())])

    def _add_note(self):
        dialog = FormDialog(self, "Nueva nota académica", 610, 400)
        topic = _combo(_topic_options(self.operations))
        options = [("Sin sesión asociada", None)]
        for row in self.operations.list_sessions(student_id=self.student_id):
            options.append((f"{_display_date(row['starts_at'])} · {row['starts_at'][11:16]}", row["id"]))
        session = _combo(options)
        recorded = _date(self.academic.db.now().date())
        note = _edit(multiline=True)
        dialog.form.addRow("Fecha", recorded)
        dialog.form.addRow("Tema", topic)
        dialog.form.addRow("Sesión", session)
        dialog.form.addRow("Nota", note)
        dialog.submit(lambda: self.academic.record_note(
            student_id=self.student_id, text=note.toPlainText(), topic_id=topic.currentData(),
            session_id=session.currentData(), recorded_on=recorded.date().toString("yyyy-MM-dd"),
        ))
        if dialog.exec():
            self.refresh()

    def _note_detail(self, *args):
        identifier = _selected_id(self.notes_table)
        for row in self.academic.notes(self.student_id):
            if row["id"] == identifier:
                _show_details(self, "Nota académica", [("Fecha", _display_date(row["recorded_on"])),
                              ("Tema", row["topic"] or ""), ("Nota", row["text"])])

    def _result_detail(self, *args):
        identifier = _selected_id(self.result_table)
        if identifier is not None:
            _show_result(self, self.academic, identifier)

    def _export(self):
        from ..reports import Reports

        filename, chosen = QFileDialog.getSaveFileName(
            self, "Exportar historial académico", "historial-academico.pdf",
            "PDF (*.pdf);;Excel (*.xlsx);;CSV (*.csv)",
        )
        if not filename:
            return
        from pathlib import Path
        if not Path(filename).suffix:
            filename += ".xlsx" if chosen.startswith("Excel") else ".csv" if chosen.startswith("CSV") else ".pdf"
        try:
            reports = Reports(self.academic.db)
            reports.write(reports.build("progress", student_id=self.student_id), filename)
        except ERRORS as error:
            QMessageBox.warning(self, "Exportación", str(error))
        else:
            QMessageBox.information(self, "Exportación", "Se guardó el historial académico.")

    def _copy(self):
        from ..reports import Reports

        try:
            message = Reports(self.academic.db).message("academic", student_id=self.student_id)
        except ERRORS as error:
            QMessageBox.warning(self, "Historial académico", str(error))
        else:
            QApplication.clipboard().setText(message)
            QMessageBox.information(self, "Resumen académico", "Se copió el resumen para WhatsApp.")
