from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from asesorias.academic import Academic
from asesorias.analytics import Analytics
from asesorias.db import Database
from asesorias.finance import Finance
from asesorias.operations import Operations, ScheduleConflict
from asesorias.rates import OFFICIAL, Rates, validate_tariff
from asesorias.reports import Reports
from asesorias.security import CREDENTIAL_KEY, automatic_backup, change_password, verify_password


class AsesoriasTest(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "asesorias.sqlite3"
        self.db = Database(self.path)
        self.addCleanup(lambda: self.db.close())
        self.day = datetime(2030, 4, 6, 14, 0)
        self.db.now = lambda: self.day - timedelta(days=1)
        self.link_services()

    def link_services(self):
        self.rates = Rates(self.db)
        self.ops = Operations(self.db)
        self.finance = Finance(self.db)
        self.academic = Academic(self.db)
        self.analytics = Analytics(self.db, self.rates, self.finance)

    def reserve(self, n=1, minutes=60, starts_at=None, **kwargs):
        students = [self.ops.save_student(name=f"Alumno de prueba {index}") for index in range(n)]
        (session,) = self.ops.create_session(
            starts_at=starts_at or self.day, duration_minutes=minutes, student_ids=students,
            status="confirmed", **kwargs,
        )
        return session, students

    def test_official_rates(self):
        for seats, minutes, pesos in (
            (1, 60, 100), (2, 120, 180), (3, 180, 375), (4, 120, 240),
            (5, 180, 440), (6, 120, 270), (8, 120, 360), (11, 60, 330),
        ):
            with self.subTest(seats=seats, minutes=minutes):
                self.assertEqual(self.rates.quote(seats, minutes).total_cents, pesos * 100)
        self.assertEqual(self.rates.quote(3, 120).price_cents, 7500)
        self.assertEqual(self.rates.quote(5, 150).price_cents, 7100)
        self.assertEqual(self.rates.quote(6, 75).price_cents, 3400)

    def test_extension_charges_only_selected_students(self):
        session, students = self.reserve(3, 120)
        self.ops.start_session(session, self.day)
        self.ops.extend_session(session, students[:2], reason="Tiempo autorizado")
        prices = [self.finance.charge_for(session, student)["amount_cents"] for student in students]
        self.assertEqual(prices, [10000, 10000, 7500])
        self.assertEqual(sum(prices), 27500)
        with self.assertRaises(ValueError):
            self.ops.extend_session(session, students[:2], 60, "Supera la duración máxima")

    def test_cancellation_requote_requires_confirmation(self):
        session, students = self.reserve(3, 120)
        self.ops.cancel_session(session, "Cambio de planes", "waive", student_id=students[2])
        before = self.finance.charge_for(session, students[0])["amount_cents"]
        preview = self.ops.preview_reprice(session, students[:2])
        self.assertEqual(before, 7500)
        self.assertIn(9000, preview.values())
        self.ops.reprice(session, students[:2])
        self.assertEqual(self.finance.charge_for(session, students[0])["amount_cents"], 9000)
        self.assertEqual(self.finance.charge_for(session, students[1])["amount_cents"], 9000)

    def test_early_departure_does_not_change_others(self):
        session, students = self.reserve(3, 120)
        self.ops.start_session(session, self.day)
        self.ops.set_attendance(session, students[0], "present", self.day, self.day + timedelta(minutes=50))
        self.ops.adjust_participant(session, students[0], "reduce", 4500, "Retiro acordado")
        self.assertEqual(self.finance.charge_for(session, students[0])["amount_cents"], 4500)
        self.assertEqual(self.finance.charge_for(session, students[1])["amount_cents"], 7500)

    def test_advance_cancellation_can_refund_credit_or_reprogram(self):
        for index, decision in enumerate(("refund", "credit", "reschedule")):
            with self.subTest(decision=decision):
                starts = self.day + timedelta(days=index)
                session, (student,) = self.reserve(starts_at=starts)
                charge = self.finance.charge_for(session, student)
                self.finance.receive_payment(student, 10000, "Efectivo", charge_id=charge["id"])
                self.assertTrue(self.ops.classify_cancellation(session, starts - timedelta(hours=12))["is_advance"])
                if decision == "reschedule":
                    replacement = self.ops.reprogram_session(
                        session, starts_at=starts + timedelta(hours=2), reason="Solicitud anticipada",
                    )
                    self.assertEqual(self.finance.charge_for(replacement, student)["pending_cents"], 0)
                else:
                    self.ops.cancel_session(session, "Avisó a tiempo", decision, refund_method="Efectivo")
                    if decision == "refund":
                        self.assertEqual(self.finance.summary(student_id=student)["refunds_cents"], 10000)
                    else:
                        self.assertEqual(self.finance.statement(student)["credit_cents"], 10000)
                self.assertEqual(self.finance.summary(student_id=student)["payment_received_cents"], 10000)

    def test_no_show_requires_explicit_financial_decision(self):
        session, (student,) = self.reserve()
        with self.assertRaises(ValueError):
            self.ops.cancel_session(session, "No acudió", "", no_show=True)
        self.assertEqual(self.ops.get_session(session)["status"], "confirmed")
        self.ops.cancel_session(session, "No acudió", "waive", no_show=True)
        self.assertEqual(self.ops.get_session(session)["status"], "no_show")
        self.assertEqual(self.finance.charge_for(session, student)["pending_cents"], 0)

    def test_finish_requires_financial_decision_for_a_recorded_absence(self):
        session, (present, absent) = self.reserve(2)
        self.ops.start_session(session, self.day)
        self.ops.set_attendance(session, present, "present", self.day)
        self.ops.set_attendance(session, absent, "absent")
        finished_at = self.day + timedelta(hours=1)
        with self.assertRaisesRegex(ValueError, "decisión de cobro"):
            self.ops.finish_session(session, finished_at)
        self.ops.cancel_session(
            session, "No acudió", "waive", student_id=absent,
            no_show=True, occurred_at=finished_at,
        )
        self.ops.finish_session(session, finished_at)
        self.assertEqual(self.finance.summary()["service_revenue_cents"], 6000)
        self.assertEqual(self.ops.get_session(session)["status"], "completed")

    def test_distinguishes_receipts_advances_and_services(self):
        session, (student,) = self.reserve()
        charge = self.finance.charge_for(session, student)
        self.finance.receive_payment(student, 10000, "Transferencia bancaria")
        before = self.finance.summary()
        self.assertEqual(before["payment_received_cents"], 10000)
        self.assertEqual(before["advances_received_cents"], 10000)
        self.assertEqual(before["credit_cents"], 10000)
        self.assertEqual(before["service_revenue_cents"], 0)
        self.finance.apply_credit(student, charge["id"], 10000)
        self.ops.start_session(session, self.day)
        self.ops.finish_session(session, self.day + timedelta(hours=1))
        after = self.finance.summary()
        self.assertEqual(after["payment_received_cents"], 10000)
        self.assertEqual(after["credit_cents"], 0)
        self.assertEqual(after["service_revenue_cents"], 10000)

    def test_confirmed_prices_survive_new_version(self):
        old, students = self.reserve(2, 120)
        version = self.rates.save({key: value * 2 for key, value in OFFICIAL.items()}, "Precios nuevos")
        new, _ = self.reserve(2, 120, starts_at=self.day + timedelta(days=2))
        self.assertEqual(self.ops.get_session(old)["agreed_price_cents"], 9000)
        self.assertEqual(self.finance.charge_for(old, students[0])["amount_cents"], 9000)
        self.assertEqual(self.ops.get_session(new)["agreed_price_cents"], 18000)
        self.assertEqual(self.ops.get_session(new)["rate_version_id"], version)

    def test_reprogramming_an_individual_preserves_prepaid_cohort_price(self):
        session, students = self.reserve(3, 120)
        first = students[0]
        original_version = self.ops.get_session(session)["rate_version_id"]
        charge = self.finance.charge_for(session, first)
        self.finance.receive_payment(first, 7500, "Efectivo", charge_id=charge["id"])
        self.rates.save({key: value * 2 for key, value in OFFICIAL.items()}, "Precios nuevos")
        new_start = self.day + timedelta(days=1)
        moved = self.ops.reprogram_session(
            session, starts_at=new_start, reason="Cambio de horario", student_id=first,
        )
        record = self.ops.get_session(moved)
        self.assertEqual(record["rate_version_id"], original_version)
        self.assertEqual(record["participant_count"], 1)
        self.assertEqual(record["total_cents"], 7500)
        self.assertEqual(self.finance.charge_for(moved, first)["applied_cents"], 7500)
        self.assertEqual(self.finance.summary()["payment_received_cents"], 7500)
        self.ops.start_session(moved, new_start)
        self.ops.extend_session(moved, [first], reason="Extensión autorizada")
        self.assertEqual(self.ops.get_session(moved)["total_cents"], 10000)

    def test_rejects_overlong_sessions_and_supports_explicit_overlap(self):
        with self.assertRaises(ValueError):
            self.reserve(minutes=210)
        original, students = self.reserve()
        with self.assertRaises(ScheduleConflict):
            self.ops.create_session(starts_at=self.day, duration_minutes=60, student_ids=students, repeat_count=3)
        self.assertEqual(len(self.ops.list_sessions()), 1)
        self.assertEqual(original, self.ops.list_sessions()[0]["id"])
        result = self.ops.create_session(
            starts_at=self.day, duration_minutes=60, student_ids=students, repeat_count=3, allow_overlap=True,
        )
        self.assertEqual(len(result), 3)

    def test_persist_after_reopen_and_restore_backup(self):
        _, (student,) = self.reserve()
        target = self.db.backup(Path(self.temp.name) / "respaldo.sqlite3")
        self.db.close()
        self.db = Database(self.path)
        self.link_services()
        self.assertEqual(self.ops.get_student(student)["name"], "Alumno de prueba 0")
        later = self.ops.save_student(name="Registro posterior")
        self.assertEqual(self.ops.get_student(later)["name"], "Registro posterior")
        self.assertTrue(self.db.restore(target).is_file())
        self.assertEqual(len(self.ops.list_students()), 1)
        self.db.verify()

    def test_invalid_rates_explain_nonincreasing_revenue(self):
        prices = OFFICIAL | {(2, 60): 4500}
        self.assertTrue(any("ingreso total" in issue for issue in validate_tariff(prices)))
        with self.assertRaisesRegex(ValueError, "ingreso total"):
            self.rates.save(prices, "Tarifa no aprobada")
        self.assertEqual(self.rates.tariff(), OFFICIAL)
        with self.assertRaisesRegex(ValueError, "pesos enteros"):
            self.rates.save(OFFICIAL | {(1, 60): 10001}, "Importe inválido", accept_warnings=True)

    def test_topics_can_be_added_and_moved_without_cycles(self):
        parent = self.ops.save_topic(name="Matemáticas")
        child = self.ops.save_topic(name="Sucesiones", parent_id=parent)
        self.assertEqual(self.ops.get_topic(child)["parent_id"], parent)
        with self.assertRaises(ValueError):
            self.ops.save_topic(parent, parent_id=child)
        self.ops.archive_topic(child)
        self.assertEqual(self.ops.get_topic(child)["active"], 0)

    def test_partial_payment_reduces_existing_debt(self):
        session, (student,) = self.reserve()
        charge = self.finance.charge_for(session, student)
        self.finance.receive_payment(student, 2500, "Efectivo", charge_id=charge["id"])
        self.assertEqual(self.finance.charge_for(session, student)["pending_cents"], 7500)
        self.assertEqual(self.finance.statement(student)["pending_cents"], 7500)

    def test_salary_examples_and_shortest_projection(self):
        for students, minutes, sessions, expected in (
            (1, 60, 4, 40000), (3, 180, 1, 37500), (4, 60, 2, 32000),
            (8, 120, 1, 36000), (11, 60, 1, 33000), (4, 120, 2, 48000),
        ):
            with self.subTest(students=students, minutes=minutes, sessions=sessions):
                result = self.analytics.estimate(students, minutes, sessions, 1, 4, 0)
                self.assertEqual(result.total_cents, expected)
                self.assertEqual(result.gross_comparison.reference_hourly_cents, Decimal("3962.5"))
        projection = self.analytics.optimize(30000, 4, 180, 3, demand=8, preparation_minutes=5, rest_minutes=10)
        self.assertTrue(projection.reached)
        self.assertEqual(projection.elapsed_minutes, 140)

    def test_local_password_hash_and_formats(self):
        change_password(self.db, "", "Contraseña de prueba")
        self.assertTrue(verify_password(self.db, "Contraseña de prueba"))
        self.assertFalse(verify_password(self.db, "otro intento"))
        self.assertNotIn("Contraseña", str(self.db.get_setting(CREDENTIAL_KEY)))
        reports = Reports(self.db)
        report = reports.build("rates")
        for suffix, signature in (("pdf", b"%PDF"), ("xlsx", b"PK"), ("csv", b"\xef\xbb\xbf")):
            with self.subTest(suffix=suffix):
                target = Path(self.temp.name) / f"tarifas.{suffix}"
                reports.write(report, target)
                self.assertTrue(target.read_bytes().startswith(signature))

    def test_periodic_backup_obeys_interval_and_has_valid_content(self):
        self.ops.save_student(name="Alumno para respaldo")
        self.assertIsNone(automatic_backup(self.db))
        self.db.set_setting("backup_frequency_hours", 6)
        target = automatic_backup(self.db)
        self.assertTrue(target.is_file())
        self.assertIsNone(automatic_backup(self.db))
        restored = Database(target)
        try:
            restored.verify()
            self.assertEqual(Operations(restored).list_students()[0]["name"], "Alumno para respaldo")
        finally:
            restored.close()


if __name__ == "__main__":
    unittest.main()
