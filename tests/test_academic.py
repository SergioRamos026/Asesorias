"""Regresiones del banco, la práctica y el historial académico."""

from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
from unittest import TestCase

from asesorias.academic import Academic
from asesorias.db import Database
from asesorias.math_templates import equivalent_answer, generate_problem, parse_parameters
from asesorias.operations import Operations


class AcademicTest(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.db = Database(Path(directory.name) / "academico.sqlite3")
        self.addCleanup(self.db.close)
        self.academic = Academic(self.db)
        operations = Operations(self.db)
        self.student = operations.save_student(name="Elena")
        self.topic = operations.save_topic(name="Álgebra")
        self.subtopic = operations.save_topic(name="Ecuaciones", parent_id=self.topic)

    def test_parametric_generator_and_symbolic_verification(self):
        problem = generate_problem(
            "Resuelve {a}*x + {b} = 0", "-b/a", parse_parameters("a=-1..1\nb=2..2"),
            "a > 0", "Divide entre {a}", Random(7),
        )
        self.assertEqual(problem, {
            "statement": "Resuelve 1*x + 2 = 0", "answer": "-2", "procedure": "Divide entre 1",
        })
        self.assertIs(equivalent_answer("(x+1)^2", "x^2+2*x+1"), True)
        self.assertIs(equivalent_answer("2*x", "3*x"), False)
        self.assertIsNone(equivalent_answer("Dos soluciones posibles", "{1, 2}"))
        with self.assertRaises(ValueError):
            generate_problem("Calcula", "open('archivo')", {}, rng=Random(0))

    def test_versions_and_scores_preserve_exercise_snapshots(self):
        first = self.academic.save_exercise(statement="Resuelve 1 + 2", answer="3", points=2,
                                            topic_id=self.topic, subtopic_id=self.subtopic)
        second = self.academic.save_exercise(statement="Resuelve 3 + 4", answer="7")
        assessment = self.academic.create_assessment(
            title="Evaluación de álgebra", kind="examen", exercise_ids=[first, second],
            randomize=True, variants=2, rng=Random(9),
        )
        variant_a = self.academic.assessment_exercises(assessment, "A")
        variant_b = self.academic.assessment_exercises(assessment, "B")
        self.assertNotEqual([item["exercise_id"] for item in variant_a], [item["exercise_id"] for item in variant_b])
        self.academic.save_exercise(first, statement="Enunciado corregido", answer="5", points=4)
        self.assertEqual([tuple(row) for row in variant_a], [tuple(row) for row in self.academic.assessment_exercises(assessment, "A")])
        responses = {item["position"]: (item["answer"], item["points"]) for item in variant_a}
        for _ in range(2):
            self.academic.record_result(assessment_id=assessment, student_id=self.student, variant="A",
                                        responses=responses, recorded_on="2026-12-07")
        results = self.academic.student_results(self.student)
        self.assertEqual(len(results), 2)
        self.assertEqual((results[0]["score"], results[0]["total_points"]), (3, 3))

    def test_assignment_review_and_mastery_are_independent(self):
        exercise = self.academic.save_exercise(statement="Resuelve 0 + 3", answer="3")
        self.academic.assign_exercises(self.student, [exercise], "2026-12-06")
        item = self.academic.assignments(self.student)[0]
        self.academic.save_exercise(exercise, statement="Enunciado actualizado", answer="5")
        self.assertEqual(item["answer"], "3")
        with self.assertRaises(ValueError):
            self.academic.review_assignment(item["id"], "Correcto", "2026-12-05")
        self.academic.review_assignment(item["id"], "Correcto", "2026-12-07")
        self.assertEqual(self.academic.assignments(self.student)[0]["outcome"], "Correcto")
        self.assertEqual(self.academic.progress(self.student), [])
        with self.assertRaises(ValueError):
            self.academic.record_progress(student_id=self.student, topic_id=self.topic, assigned=2, correct=3,
                                          initial_level="No evaluado", current_level="Básico")
        self.academic.record_progress(student_id=self.student, topic_id=self.topic, assigned=3, correct=2,
                                      initial_level="No evaluado", current_level="Básico")
        self.assertEqual(self.academic.progress(self.student)[0]["current_level"], "Básico")
