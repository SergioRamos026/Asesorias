"""Regresiones del libro mayor y de la conservación por pago."""
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from asesorias.db import Database
from asesorias.finance import Finance
from asesorias.operations import Operations


class FinancialLedgerTests(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = Database(Path(folder.name) / "finance.sqlite3")
        self.addCleanup(self.db.close)
        self.clock = datetime(2026, 4, 6, 9)
        self.db.now = lambda: self.clock
        self.operations = Operations(self.db)
        self.finance = Finance(self.db)
        self.student = self.operations.save_student(name="Ana Rivera", phone="6621111111")

    def session(self, hours=1):
        return self.operations.create_session(
            starts_at=self.clock + timedelta(days=7),
            duration_minutes=hours * 60,
            student_ids=(self.student,),
            status="confirmed",
        )[0]

    def assert_payment(self, payment_id, *, applied, available, refunded):
        receipt = self.finance.payment_receipt(payment_id)
        self.assertEqual(receipt["applied_cents"], applied)
        self.assertEqual(receipt["credit_cents"], available)
        self.assertEqual(receipt["refunded_cents"], refunded)
        self.assertEqual(receipt["amount_cents"], applied + available + refunded)

    def test_retroactive_refund_cannot_spend_credit_used_on_an_intervening_day(self):
        session_id = self.session()
        charge_id = self.finance.charge_for(session_id, self.student)["id"]
        payment = self.finance.receive_payment(self.student, 10000, "Efectivo")
        original_date = self.clock
        self.clock += timedelta(days=1)
        self.finance.apply_credit(self.student, charge_id, 10000)
        self.clock += timedelta(days=1)
        self.finance.release_to_credit(charge_id, 5000, "Se autorizó devolver la mitad")
        with self.assertRaisesRegex(ValueError, "fondos disponibles"):
            self.finance.refund(self.student, 2500, "Efectivo", "Registro posterior", occurred_at=original_date)
        self.assert_payment(payment, applied=5000, available=5000, refunded=0)

        self.finance.refund(self.student, 2000, "Efectivo", "Devolución del saldo disponible")
        self.assert_payment(payment, applied=5000, available=3000, refunded=2000)
        self.assertEqual(self.finance.summary()["cash_flow_cents"], 8000)

    def test_transfer_preserves_original_receipt_and_credit_excess(self):
        session_id = self.session(hours=2)
        charge_id = self.finance.charge_for(session_id, self.student)["id"]
        payment = self.finance.receive_payment(self.student, 17000, "Efectivo", charge_id=charge_id)
        target = self.operations.reprogram_session(
            session_id, starts_at=self.clock + timedelta(days=8), reason="Cambio de horario", duration_minutes=60,
        )
        self.assertEqual(self.finance.charge_for(session_id, self.student)["applied_cents"], 0)
        self.assertEqual(self.finance.charge_for(target, self.student)["applied_cents"], 10000)
        self.assert_payment(payment, applied=10000, available=7000, refunded=0)
        self.assertEqual(self.finance.summary()["payment_received_cents"], 17000)
        self.assertEqual(self.finance.summary()["credit_cents"], 7000)

    def test_gross_and_cash_are_independent_of_a_reverted_discount(self):
        session_id = self.session()
        charge_id = self.finance.charge_for(session_id, self.student)["id"]
        self.finance.receive_payment(self.student, 10000, "Efectivo", charge_id=charge_id)
        self.operations.start_session(session_id)
        self.operations.extend_session(session_id, [self.student], 30, "Trabajo adicional")
        self.finance.adjust_charge(session_id, self.student, 10500, "Descuento")
        self.finance.adjust_charge(session_id, self.student, 12500, "Se retiró el descuento")
        self.finance.refund(self.student, 1000, "Efectivo", "Descuento acordado", charge_id=charge_id)
        self.finance.record_expense("Transporte", "Traslado", 1000)
        self.clock += timedelta(minutes=90)
        self.operations.finish_session(session_id)

        summary = self.finance.summary()
        self.assertEqual(summary["gross_service_revenue_cents"], 12500)
        self.assertEqual(summary["service_revenue_cents"], 11500)
        self.assertEqual(summary["net_profit_cents"], 10500)
        self.assertEqual(summary["cash_flow_cents"], 8000)
