from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from asesorias.analytics import Analytics
from asesorias.db import Database
from asesorias.finance import Finance
from asesorias.operations import Operations
from asesorias.rates import OFFICIAL, Rates


class AnalyticsTest(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.db = Database(Path(temporary.name) / "asesorias.sqlite3")
        self.addCleanup(self.db.close)
        self.finance = Finance(self.db)
        self.rates = Rates(self.db)
        self.analytics = Analytics(self.db, self.rates, self.finance)

    def test_projection_uses_linear_group_tier_under_demand_limit(self):
        projection = self.analytics.optimize(
            100000, 12, 105, 4, demand=10, preparation_minutes=5, rest_minutes=15,
        )
        self.assertFalse(projection.reached)
        self.assertEqual(projection.total_cents, 38000)
        self.assertEqual(projection.elapsed_minutes, 95)
        self.assertEqual(projection.seats, 10)

    def test_projection_checks_smaller_groups_when_rate_warning_is_accepted(self):
        warned_rates = dict(OFFICIAL)
        warned_rates[2, 60] = 4000
        self.rates.save(warned_rates, "Tarifa con advertencia", accept_warnings=True)
        projection = self.analytics.optimize(9000, 2, 60, 1, durations=(60,))
        self.assertTrue(projection.reached)
        self.assertEqual(projection.total_cents, 10000)
        self.assertEqual(projection.seats, 1)

    def test_service_history_and_goals_use_recognition_day(self):
        operations = Operations(self.db)
        start = datetime(2030, 4, 6, 23, 30)
        end = start + timedelta(hours=1)
        self.db.now = lambda: end
        student = operations.save_student(name="Alumna de prueba")
        (session,) = operations.create_session(
            starts_at=start, duration_minutes=60, student_ids=[student], status="confirmed",
        )
        operations.start_session(session, start)
        operations.finish_session(session, end)
        self.finance.record_expense("Transporte", "Viaje", 2000, session_id=session)

        goal_id = self.analytics.keep_goal("Meta diaria", "day", 15000, "net")
        goal = self.analytics.goals()[0]
        self.assertEqual(goal["actual_cents"], 8000)
        self.assertEqual(goal["missing_cents"], 7000)

        history = self.analytics.history(start.date(), end.date(), "day")
        first_day, second_day = (bucket for _, _, bucket in history["buckets"])
        self.assertEqual(first_day["hourly_cents"], 0)
        self.assertEqual(second_day["hourly_cents"], Decimal(10000))
        self.assertEqual(history["groups"]["size"][1], [1, 10000, 60, 2000])

        self.analytics.set_goal_active(goal_id, False)
        self.assertEqual(self.analytics.goals(), [])
        self.assertEqual(self.analytics.goals(include_archived=True)[0]["id"], goal_id)


if __name__ == "__main__":
    unittest.main()
