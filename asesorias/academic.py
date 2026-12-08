"""Historial académico, banco de ejercicios y evaluaciones con versiones."""

from datetime import date, datetime
from math import isfinite
from random import Random

from .math_templates import generate_problem, parse_parameters, validate_template

DEFAULT_LEVELS = ("No evaluado", "Insuficiente", "Básico", "En desarrollo", "Competente", "Dominado")


def _required(value, name):
    text = _clean(value)
    if not text:
        raise ValueError(f"Captura {name}.")
    return text


def _integer(value, minimum, label):
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ValueError(f"{label} debe ser un entero de al menos {minimum}.")
    return value


def _clean(value):
    return "" if value is None else str(value).strip()


class Academic:
    def __init__(self, db):
        self.db = db

    def mastery_levels(self):
        configured = self.db.get_setting("mastery_levels", DEFAULT_LEVELS)
        return tuple(configured or DEFAULT_LEVELS)

    def _date(self, value):
        if value is None:
            return self.db.now().date().isoformat()
        if isinstance(value, datetime):
            return value.date().isoformat()
        try:
            return date.fromisoformat(str(value)).isoformat()
        except ValueError as error:
            raise ValueError("Captura una fecha válida.") from error

    def _topics(self, topic_id, subtopic_id):
        if subtopic_id is not None:
            cursor = subtopic_id
            ancestors = set()
            while cursor is not None and cursor not in ancestors:
                ancestors.add(cursor)
                row = self.db.one("SELECT parent_id FROM topics WHERE id = ?", (cursor,))
                cursor = row["parent_id"] if row else None
            if topic_id is None or topic_id == subtopic_id or topic_id not in ancestors:
                raise ValueError("El subtema debe pertenecer al tema elegido.")
        return topic_id, subtopic_id

    def list_exercises(self, search="", topic_id=None, difficulty=None, active=None):
        search = f"%{search.strip()}%"
        return self.db.query(
            """SELECT e.*, t.name AS topic, s.name AS subtopic FROM exercises e
               LEFT JOIN topics t ON t.id=e.topic_id LEFT JOIN topics s ON s.id=e.subtopic_id
               WHERE (e.statement LIKE ? OR e.tags LIKE ? OR COALESCE(t.name, '') LIKE ?
                      OR COALESCE(s.name, '') LIKE ? OR e.answer LIKE ?)
                 AND (? IS NULL OR e.topic_id=? OR e.subtopic_id=?)
                 AND (? IS NULL OR e.difficulty=?) AND (? IS NULL OR e.active=?)
               ORDER BY e.id DESC""",
            (search, search, search, search, search, topic_id, topic_id, topic_id,
             difficulty, difficulty, active, active),
        )

    def get_exercise(self, exercise_id):
        return self.db.one("SELECT * FROM exercises WHERE id=?", (exercise_id,))

    def save_exercise(self, exercise_id=None, *, statement, topic_id=None, subtopic_id=None,
                      difficulty="", answer="", procedure="", points=1, tags="", notes="",
                      template_id=None, active=True):
        with self.db.transaction():
            topic_id, subtopic_id = self._topics(topic_id, subtopic_id)
            data = (_required(statement, "el enunciado"), topic_id, subtopic_id, _clean(difficulty),
                    _clean(answer), _clean(procedure), _integer(points, 1, "El puntaje"),
                    _clean(tags), _clean(notes), template_id, int(bool(active)))
            if exercise_id is None:
                return self.db.execute(
                    """INSERT INTO exercises(statement,topic_id,subtopic_id,difficulty,answer,procedure,
                                             points,tags,notes,template_id,active) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                    data,
                ).lastrowid
            if not self.db.execute(
                """UPDATE exercises SET statement=?,topic_id=?,subtopic_id=?,difficulty=?,answer=?,
                          procedure=?,points=?,tags=?,notes=?,template_id=?,active=? WHERE id=?""",
                (*data, exercise_id),
            ).rowcount:
                raise ValueError("No se encontró el ejercicio.")
            return exercise_id

    def archive_exercise(self, exercise_id, archived=True):
        with self.db.transaction():
            self.db.execute("UPDATE exercises SET active=? WHERE id=?", (int(not archived), exercise_id))

    def assignments(self, student_id):
        return self.db.query(
            """SELECT * FROM academic_assignments WHERE student_id=? ORDER BY assigned_on DESC,id DESC""",
            (student_id,),
        )

    def assign_exercises(self, student_id, exercise_ids, assigned_on=None):
        if not exercise_ids:
            raise ValueError("Selecciona al menos un ejercicio.")
        assigned_on = self._date(assigned_on)
        with self.db.transaction():
            for identifier in dict.fromkeys(exercise_ids):
                row = self.get_exercise(identifier)
                if row is None or not row["active"]:
                    raise ValueError("Selecciona ejercicios activos del banco.")
                self.db.execute(
                    """INSERT INTO academic_assignments(student_id,exercise_id,statement,answer,assigned_on)
                       VALUES (?,?,?,?,?)""",
                    (student_id, identifier, row["statement"], row["answer"], assigned_on),
                )

    def review_assignment(self, assignment_id, outcome, reviewed_on=None, notes=""):
        if outcome not in ("Asignado", "Correcto", "Incorrecto"):
            raise ValueError("Selecciona un resultado válido.")
        reviewed_on = None if outcome == "Asignado" else self._date(reviewed_on)
        with self.db.transaction():
            row = self.db.one("SELECT assigned_on FROM academic_assignments WHERE id=?", (assignment_id,))
            if row is None:
                raise ValueError("No se encontró el ejercicio asignado.")
            if reviewed_on and reviewed_on < row["assigned_on"]:
                raise ValueError("La revisión debe ocurrir a partir de la fecha de asignación.")
            self.db.execute(
                "UPDATE academic_assignments SET outcome=?,reviewed_on=?,notes=? WHERE id=?",
                (outcome, reviewed_on, _clean(notes), assignment_id),
            )

    def list_templates(self, active=None):
        return self.db.query(
            """SELECT t.*, topics.name AS topic FROM exercise_templates t
               LEFT JOIN topics ON topics.id=t.topic_id
               WHERE (? IS NULL OR t.active=?) ORDER BY t.name COLLATE NOCASE""",
            (active, active),
        )

    def get_template(self, template_id):
        return self.db.one("SELECT * FROM exercise_templates WHERE id=?", (template_id,))

    def save_template(self, template_id=None, *, name, statement_pattern, answer_expression,
                      parameters="", constraints="", procedure="", topic_id=None, subtopic_id=None,
                      difficulty="", points=1, active=True):
        name = _required(name, "el nombre")
        statement_pattern = _required(statement_pattern, "el enunciado")
        answer_expression = _required(answer_expression, "la expresión de respuesta")
        parameters = _clean(parameters)
        constraints = _clean(constraints)
        procedure = _clean(procedure)
        validate_template(statement_pattern, answer_expression, parse_parameters(parameters), constraints, procedure)
        with self.db.transaction():
            self._topics(topic_id, subtopic_id)
            data = (name, statement_pattern, answer_expression, parameters, constraints, procedure,
                    topic_id, subtopic_id, _clean(difficulty), _integer(points, 1, "El puntaje"),
                    int(bool(active)))
            if template_id is None:
                return self.db.execute(
                    """INSERT INTO exercise_templates(name,statement_pattern,answer_expression,
                               parameters,constraints,procedure,topic_id,subtopic_id,difficulty,points,active)
                               VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                    data,
                ).lastrowid
            if not self.db.execute(
                """UPDATE exercise_templates SET name=?,statement_pattern=?,answer_expression=?,
                          parameters=?,constraints=?,procedure=?,topic_id=?,subtopic_id=?,difficulty=?,
                          points=?,active=? WHERE id=?""",
                (*data, template_id),
            ).rowcount:
                raise ValueError("No se encontró la plantilla.")
            return template_id

    def generate(self, template_id):
        template = self.get_template(template_id)
        if template is None:
            raise ValueError("No se encontró la plantilla.")
        problem = generate_problem(template["statement_pattern"], template["answer_expression"],
                                   parse_parameters(template["parameters"]), template["constraints"],
                                   template["procedure"])
        return {key: template[key] for key in ("topic_id", "subtopic_id", "difficulty", "points")} | {
            **problem, "template_id": template_id,
        }

    def list_assessments(self):
        return self.db.query(
            """SELECT a.*, COUNT(DISTINCT e.variant) AS variants,
                      SUM(CASE WHEN e.variant='A' THEN 1 ELSE 0 END) AS exercise_count
               FROM assessments a LEFT JOIN assessment_exercises e ON a.id=e.assessment_id
               GROUP BY a.id ORDER BY a.created_on DESC, a.id DESC"""
        )

    def get_assessment(self, assessment_id):
        return self.db.one("SELECT * FROM assessments WHERE id=?", (assessment_id,))

    def variants(self, assessment_id):
        return [row["variant"] for row in self.db.query(
            "SELECT DISTINCT variant FROM assessment_exercises WHERE assessment_id=? ORDER BY variant",
            (assessment_id,),
        )]

    def assessment_exercises(self, assessment_id, variant="A"):
        return self.db.query(
            "SELECT * FROM assessment_exercises WHERE assessment_id=? AND variant=? ORDER BY position",
            (assessment_id, variant),
        )

    def create_assessment(self, *, title, kind, exercise_ids, count=None, variants=1,
                          randomize=False, instructions="", rng=None):
        title = _required(title, "el título de la evaluación")
        if kind not in ("examen", "práctica"):
            raise ValueError("Selecciona examen o práctica.")
        _integer(variants, 1, "La cantidad de versiones")
        if variants > 26:
            raise ValueError("Se admiten hasta 26 versiones por evaluación.")
        exercise_ids = list(dict.fromkeys(exercise_ids))
        count = len(exercise_ids) if count is None else count
        _integer(count, 1, "La cantidad de ejercicios")
        if count > len(exercise_ids):
            raise ValueError("Selecciona suficientes ejercicios para cubrir la cantidad indicada.")
        if variants > 1 and not randomize:
            raise ValueError("Activa la selección aleatoria para crear varias versiones.")
        rng = rng or Random()
        orders = []
        if randomize:
            seen = set()
            for _ in range(100 * variants):
                order = tuple(rng.sample(exercise_ids, count))
                if order not in seen:
                    seen.add(order)
                    orders.append(order)
                    if len(orders) == variants:
                        break
            if len(orders) != variants:
                raise ValueError("Selecciona más ejercicios, aumenta la cantidad por versión o reduce las versiones.")
        else:
            orders.append(tuple(exercise_ids[:count]))
        with self.db.transaction():
            bank = {exercise_id: self.get_exercise(exercise_id) for exercise_id in exercise_ids}
            if any(row is None or not row["active"] for row in bank.values()):
                raise ValueError("El banco contiene ejercicios archivados o inexistentes.")
            assessment_id = self.db.execute(
                "INSERT INTO assessments(title,kind,instructions,created_on) VALUES (?,?,?,?)",
                (title, kind, _clean(instructions), self._date(None)),
            ).lastrowid
            for letter, order in zip("ABCDEFGHIJKLMNOPQRSTUVWXYZ", orders):
                for position, exercise_id in enumerate(order, start=1):
                    row = bank[exercise_id]
                    self.db.execute(
                        """INSERT INTO assessment_exercises(assessment_id,variant,position,exercise_id,
                                                           statement,answer,procedure,points)
                           VALUES (?,?,?,?,?,?,?,?)""",
                        (assessment_id, letter, position, exercise_id, row["statement"], row["answer"],
                         row["procedure"], row["points"]),
                    )
            return assessment_id

    def record_result(self, *, assessment_id, student_id, variant, responses, recorded_on=None, notes=""):
        with self.db.transaction():
            exercises = self.assessment_exercises(assessment_id, variant)
            if not exercises or set(responses) != {row["position"] for row in exercises}:
                raise ValueError("Captura una calificación para cada ejercicio de esta versión.")
            values = []
            for exercise in exercises:
                position = exercise["position"]
                response, score = responses[position]
                try:
                    score = float(score)
                except (TypeError, ValueError) as error:
                    raise ValueError(f"La calificación del ejercicio {position} debe ser numérica.") from error
                if not isfinite(score) or not 0 <= score <= exercise["points"]:
                    raise ValueError(f"La calificación del ejercicio {position} debe estar entre 0 y {exercise['points']}.")
                values.append((position, _clean(response), score))
            recorded_on = self._date(recorded_on)
            result_id = self.db.execute(
                """INSERT INTO assessment_results(assessment_id,student_id,variant,recorded_on,notes)
                   VALUES (?,?,?,?,?)""",
                (assessment_id, student_id, variant, recorded_on, _clean(notes)),
            ).lastrowid
            for position, response, score in values:
                self.db.execute(
                    "INSERT INTO assessment_answers(result_id,position,response,score) VALUES (?,?,?,?)",
                    (result_id, position, response, score),
                )
            return result_id

    def _results(self, field, entity_id):
        return self.db.query(
            f"""SELECT r.*, a.title, s.name AS student, COALESCE(SUM(ra.score), 0) AS score,
                       COALESCE(SUM(e.points), 0) AS total_points
                FROM assessment_results r JOIN assessments a ON a.id=r.assessment_id
                JOIN students s ON s.id=r.student_id
                LEFT JOIN assessment_answers ra ON ra.result_id=r.id
                LEFT JOIN assessment_exercises e ON e.assessment_id=r.assessment_id
                    AND e.variant=r.variant AND e.position=ra.position
                WHERE r.{field}=? GROUP BY r.id ORDER BY r.recorded_on DESC, r.id DESC""",
            (entity_id,),
        )

    def student_results(self, student_id):
        return self._results("student_id", student_id)

    def assessment_results(self, assessment_id):
        return self._results("assessment_id", assessment_id)

    def result_answers(self, result_id):
        return self.db.query(
            """SELECT e.position,e.statement,e.answer,e.points,a.response,a.score
               FROM assessment_results r JOIN assessment_answers a ON a.result_id=r.id
               JOIN assessment_exercises e ON e.assessment_id=r.assessment_id
                    AND e.variant=r.variant AND e.position=a.position
               WHERE r.id=? ORDER BY e.position""",
            (result_id,),
        )

    def progress(self, student_id, topic_id=None):
        return self.db.query(
            """SELECT p.*, t.name AS topic FROM academic_progress p JOIN topics t ON t.id=p.topic_id
               WHERE p.student_id=? AND (? IS NULL OR p.topic_id=?)
               ORDER BY p.recorded_on DESC, p.id DESC""",
            (student_id, topic_id, topic_id),
        )

    def record_progress(self, *, student_id, topic_id, initial_level, current_level, recorded_on=None,
                        assigned=0, correct=0, incorrect=0, difficulties="", mistakes="", strengths="",
                        recommendations="", objectives="", notes=""):
        levels = self.mastery_levels()
        if initial_level not in levels or current_level not in levels:
            raise ValueError("Selecciona niveles de dominio de la configuración vigente.")
        _integer(assigned, 0, "La cantidad asignada")
        _integer(correct, 0, "La cantidad correcta")
        _integer(incorrect, 0, "La cantidad incorrecta")
        if correct + incorrect > assigned:
            raise ValueError("La suma de correctos e incorrectos supera los ejercicios asignados.")
        with self.db.transaction():
            return self.db.execute(
                """INSERT INTO academic_progress(student_id,topic_id,recorded_on,initial_level,current_level,
                   level_index,assigned,correct,incorrect,difficulties,mistakes,strengths,recommendations,
                   objectives,notes) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (student_id, topic_id, self._date(recorded_on), initial_level, current_level,
                 levels.index(current_level), assigned, correct, incorrect, _clean(difficulties),
                 _clean(mistakes), _clean(strengths), _clean(recommendations), _clean(objectives), _clean(notes)),
            ).lastrowid

    def notes(self, student_id):
        return self.db.query(
            """SELECT n.*, t.name AS topic FROM academic_notes n LEFT JOIN topics t ON t.id=n.topic_id
               WHERE n.student_id=? ORDER BY n.recorded_on DESC, n.id DESC""",
            (student_id,),
        )

    def record_note(self, *, student_id, text, topic_id=None, session_id=None, recorded_on=None):
        with self.db.transaction():
            if session_id is not None and self.db.one(
                "SELECT 1 FROM session_participants WHERE session_id=? AND student_id=?",
                (session_id, student_id),
            ) is None:
                raise ValueError("El alumno no está asociado a esa sesión.")
            return self.db.execute(
                "INSERT INTO academic_notes(student_id,topic_id,session_id,recorded_on,text) VALUES (?,?,?,?,?)",
                (student_id, topic_id, session_id, self._date(recorded_on), _required(text, "la nota académica")),
            ).lastrowid

    def session_exercises(self, session_id):
        return self.db.query(
            """SELECT e.*, t.name AS topic FROM session_exercises se JOIN exercises e ON e.id=se.exercise_id
               LEFT JOIN topics t ON t.id=e.topic_id WHERE se.session_id=? ORDER BY e.id""",
            (session_id,),
        )

    def set_session_exercises(self, session_id, exercise_ids):
        with self.db.transaction():
            if self.db.one("SELECT 1 FROM sessions WHERE id=?", (session_id,)) is None:
                raise ValueError("No se encontró la sesión.")
            self.db.execute("DELETE FROM session_exercises WHERE session_id=?", (session_id,))
            for exercise_id in dict.fromkeys(exercise_ids):
                self.db.execute(
                    "INSERT INTO session_exercises(session_id,exercise_id) VALUES (?,?)",
                    (session_id, exercise_id),
                )
