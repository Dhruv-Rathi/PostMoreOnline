import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from postmore import auth, db, points  # noqa: E402


class PureRules(unittest.TestCase):
    def award(self, **overrides):
        args = dict(prior_dates=set(), counted_today=0, today="2026-12-23", source="manual", quality=None, week_awards=set())
        args.update(overrides)
        return points.compute_award(**args)

    def test_first_post_is_base_points_only(self):
        result = self.award()
        self.assertEqual(result["points"], 10)
        self.assertEqual(result["streak"], 1)

    def test_streak_bonus_scales_then_caps(self):
        dates = {f"2026-12-{d}" for d in range(14, 23)}  # 9 prior consecutive days
        result = self.award(prior_dates=dates)
        labels = {i["label"]: i["points"] for i in result["items"]}
        self.assertEqual(labels["10-day streak"], 14)  # capped at 7 days x 2

    def test_streak_two_days(self):
        result = self.award(prior_dates={"2026-12-22"})
        self.assertIn({"label": "2-day streak", "points": 4}, result["items"])

    def test_daily_cap_awards_nothing(self):
        result = self.award(counted_today=2, prior_dates={"2026-12-23"})
        self.assertFalse(result["counted"])
        self.assertEqual(result["points"], 0)

    def test_second_post_same_day_has_no_streak_or_weekly_bonus(self):
        result = self.award(counted_today=1, prior_dates={"2026-12-21", "2026-12-22", "2026-12-23"})
        self.assertEqual(result["points"], 10)

    def test_weekly_bonuses_once(self):
        # Mon 21st and Tue 22nd posted; Wed 23rd makes 3 days in ISO week 52.
        result = self.award(prior_dates={"2026-12-21", "2026-12-22"})
        self.assertEqual(result["new_week_keys"], ["week:2026-W52:3"])
        paid = self.award(prior_dates={"2026-12-21", "2026-12-22"}, week_awards={"week:2026-W52:3"})
        self.assertEqual(paid["new_week_keys"], [])

    def test_quality_and_source_bonuses(self):
        result = self.award(quality=4.2, source="starter")
        self.assertEqual(result["points"], 10 + 5 + 10)
        self.assertEqual(self.award(quality=3.9, source="trend")["points"], 10 + 5)

    def test_streak_survives_until_midnight_but_not_two_days(self):
        self.assertEqual(points.current_streak({"2026-12-22", "2026-12-21"}, "2026-12-23"), 2)
        self.assertEqual(points.current_streak({"2026-12-20"}, "2026-12-23"), 0)

    def test_best_streak(self):
        self.assertEqual(points.best_streak({"2026-01-01", "2026-01-02", "2026-01-03", "2026-01-10"}), 3)

    def test_levels(self):
        self.assertEqual(points.level_for(0)["name"], "Spark")
        self.assertEqual(points.level_for(100)["name"], "Creator")
        self.assertEqual(points.level_for(5000)["next"], None)

    def test_local_today_uses_browser_offset(self):
        moment = datetime(2026, 12, 23, 22, 0, tzinfo=timezone.utc)
        self.assertEqual(points.local_today(-330, moment), "2026-12-24")  # IST is UTC+5:30
        self.assertEqual(points.local_today(300, moment), "2026-12-23")  # US Eastern


class DatabaseBacked(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        os.environ["POSTMORE_DB"] = str(Path(self.dir.name) / "test.db")
        db.init()
        with db.db() as conn:
            self.user = auth.create_user(conn, "creator_one", "correct horse battery")

    def tearDown(self):
        os.environ.pop("POSTMORE_DB", None)
        self.dir.cleanup()

    def log(self, when, **kwargs):
        with db.db() as conn:
            return points.log_post(conn, self.user, platform="LinkedIn", url=kwargs.pop("url", ""),
                                   draft_id=kwargs.pop("draft_id", None), tz_offset=0, now=when)

    def test_full_week_awards_streak_weekly_and_badges(self):
        monday = datetime(2026, 12, 21, 12, tzinfo=timezone.utc)
        totals = [self.log(monday + timedelta(days=d))["points"] for d in range(5)]
        # Day1 10; Day2 10+4; Day3 10+6+20(3 days); Day4 10+8; Day5 10+10+30(5 days)
        self.assertEqual(totals, [10, 14, 36, 18, 50])
        with db.db() as conn:
            progress = points.progress(conn, self.user)
        earned = {b["code"] for b in progress["badges"] if b["earned"]}
        self.assertTrue({"first_post", "streak_3", "weekly_warrior"} <= earned)
        self.assertNotIn("streak_7", earned)

    def test_daily_cap_in_database(self):
        when = datetime(2026, 12, 23, 9, tzinfo=timezone.utc)
        self.assertEqual(self.log(when)["points"], 10)
        self.assertEqual(self.log(when)["points"], 10)
        third = self.log(when)
        self.assertFalse(third["counted"])
        self.assertEqual(third["total_points"], 20)

    def test_duplicate_url_rejected(self):
        when = datetime(2026, 12, 23, 9, tzinfo=timezone.utc)
        self.log(when, url="https://example.com/p/1")
        with self.assertRaises(ValueError):
            self.log(when, url="https://example.com/p/1")

    def test_bad_url_rejected(self):
        with self.assertRaises(ValueError):
            self.log(datetime(2026, 12, 23, tzinfo=timezone.utc), url="javascript:alert(1)")

    def test_draft_can_only_be_logged_once_and_carries_bonuses(self):
        with db.db() as conn:
            draft = conn.execute(
                "INSERT INTO drafts (user_id, idea, post_type, platform, tone, language, content, source, quality) "
                "VALUES (?, 'i', 'Story', 'LinkedIn', 'Casual', 'hi-IN', 'c', 'starter', 4.5)", (self.user,)
            ).lastrowid
        when = datetime(2026, 12, 23, 9, tzinfo=timezone.utc)
        result = self.log(when, draft_id=draft)
        self.assertEqual(result["points"], 10 + 5 + 10)
        with self.assertRaises(ValueError):
            self.log(when, draft_id=draft)

    def test_cannot_log_someone_elses_draft(self):
        with db.db() as conn:
            other = auth.create_user(conn, "someone_else", "another long password")
            draft = conn.execute(
                "INSERT INTO drafts (user_id, idea, post_type, platform, tone, language, content) "
                "VALUES (?, 'i', 'Story', 'X', 'Casual', 'en-IN', 'c')", (other,)
            ).lastrowid
        with self.assertRaises(ValueError):
            self.log(datetime(2026, 12, 23, tzinfo=timezone.utc), draft_id=draft)

    def test_leaderboard_orders_by_points(self):
        when = datetime.now(timezone.utc)
        with db.db() as conn:
            other = auth.create_user(conn, "rival_two", "yet another password")
        self.log(when)
        self.log(when)
        with db.db() as conn:
            points.log_post(conn, other, platform="X", url="", draft_id=None, tz_offset=0, now=when)
            board = points.leaderboard(conn, self.user, "all")
        self.assertEqual([row["username"] for row in board], ["creator_one", "rival_two"])
        self.assertTrue(board[0]["you"])


class Auth(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        os.environ["POSTMORE_DB"] = str(Path(self.dir.name) / "auth.db")
        db.init()

    def tearDown(self):
        os.environ.pop("POSTMORE_DB", None)
        self.dir.cleanup()

    def test_signup_login_session_logout(self):
        with db.db() as conn:
            user_id = auth.create_user(conn, "Alice_1", "a long enough password")
            self.assertEqual(auth.verify_login(conn, "alice_1", "a long enough password"), user_id)  # case-insensitive
            self.assertIsNone(auth.verify_login(conn, "alice_1", "wrong password!!"))
            self.assertIsNone(auth.verify_login(conn, "nobody", "a long enough password"))
            token = auth.create_session(conn, user_id)
            self.assertEqual(auth.session_user(conn, token)["username"], "Alice_1")
            auth.delete_session(conn, token)
            self.assertIsNone(auth.session_user(conn, token))

    def test_validation_and_duplicates(self):
        with db.db() as conn:
            with self.assertRaises(ValueError):
                auth.create_user(conn, "a", "a long enough password")
            with self.assertRaises(ValueError):
                auth.create_user(conn, "valid_name", "short")
            auth.create_user(conn, "valid_name", "a long enough password")
            with self.assertRaises(ValueError):
                auth.create_user(conn, "VALID_NAME", "a long enough password")

    def test_password_not_stored_in_plain_text(self):
        with db.db() as conn:
            auth.create_user(conn, "bob_builder", "super secret passphrase")
            row = conn.execute("SELECT pw_hash, salt FROM users").fetchone()
        self.assertNotIn("super secret", row["pw_hash"] + row["salt"])


if __name__ == "__main__":
    unittest.main()
