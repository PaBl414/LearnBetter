"""Verify registration scoring and persistent restrictions with SQLCipher."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import secrets
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from server.accounts import Accounts
from server.database import database


IP = "192.168.10.24"
OTHER_IP = "192.168.10.25"
MAC = "00:12:ab:ab:ab:cd"
FINGERPRINT = {"platform": "windows", "browser": "firefox", "language": "pl-pl", "zone": "Europe/Warsaw",
               "screen": "10x5", "cores": "8", "touch": "no", "depth": "24"}
PASSWORD = "a local test credential"


class RegistrationTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory(dir=Path.cwd())))
        self.key = secrets.token_bytes(32)
        self.now = 2_000_000_000
        self.reopen()
        self.browser = self.risk.browser_cookie(None)

    def reopen(self):
        self.store = Accounts(self.root, key=self.key)
        self.risk = self.store.registration
        self.risk.clock = lambda: self.now

    def register(self, name="first", *, ip=IP, mac=MAC, browser=None, fp=None, **extra):
        return self.store.register(name, PASSWORD, ip, mac, browser or self.browser, fp or {}, **extra)

    def solve(self, name, challenge, **extra):
        nonce = challenge["captcha"]
        return self.register(name, case=challenge["case"], nonce=nonce, captcha=self.risk.captcha_answer(nonce), **extra)

    def test_wait_starts_after_captcha_and_survives_restart_and_expiry(self):
        self.assertTrue(self.register()[0]["ok"])
        self.now += 601
        fresh = self.risk.browser_cookie(None)
        client = {"browser": fresh, "ip": OTHER_IP}
        challenge, _ = self.register("second", **client)
        self.assertEqual(challenge["status"], "captcha")
        self.now += 301
        expired, _ = self.solve("second", challenge, **client)
        self.assertEqual(expired["status"], "captcha")
        self.assertNotEqual(challenge["captcha"], expired["captcha"])
        wait, _ = self.solve("second", expired, **client)
        self.assertEqual((wait["status"], wait["retry_after"]), ("wait", 120))
        self.now += 40
        self.reopen()
        resumed, _ = self.register("second", **client, case=wait["case"])
        self.assertEqual(resumed["retry_after"], 80)
        self.now += 81
        self.assertTrue(self.register("second", **client, case=wait["case"])[0]["ok"])

    def test_accessible_confirmation_preserves_wait(self):
        with patch.object(self.risk, "score", return_value=(60, 10, 0)):
            challenge, _ = self.register()
            self.assertEqual(challenge["status"], "captcha")
            case = challenge["case"]
            with self.assertRaises(ValueError):
                self.risk.admin(case, "verify_captcha")
            pending, _ = self.register(case=case, assistance=True)
            self.assertTrue(pending["assistance"])
            with self.assertRaises(ValueError):
                self.risk.admin("f" * 32, "verify_captcha")
            self.risk.admin(case, "verify_captcha")
            wait, _ = self.register(case=case)
            self.assertEqual((wait["status"], wait["retry_after"]), ("wait", 900))
            self.now += 899
            self.assertEqual(self.register(case=case)[0]["retry_after"], 1)
            self.now += 1
            self.assertTrue(self.register(case=case)[0]["ok"])

    def test_failed_captchas_escalate_to_a_timed_one_use_code(self):
        self.assertTrue(self.register()[0]["ok"])
        result, _ = self.register("second")
        self.assertEqual(result["status"], "captcha")
        for _ in range(3):
            result, _ = self.register("second", case=result["case"], nonce=result["captcha"], captcha="?")
        self.assertEqual(result["status"], "admin")
        code = self.risk.admin(result["case"], "issue")
        self.now += 601
        stale, _ = self.register("second", case=result["case"], code=code)
        self.assertTrue(stale["incorrect"])
        new_code = self.risk.admin(result["case"], "issue")
        self.assertTrue(self.register("second", case=result["case"], code=new_code)[0]["ok"])
        again, _ = self.register("third", case=result["case"], code=new_code)
        self.assertFalse(again["ok"])
        self.assertNotEqual(again["case"], result["case"])
        self.assertIsNotNone(self.store.authenticate("first", PASSWORD, IP, MAC))

    def test_groups_caps_retention_and_account_deletion(self):
        _, token = self.register(fp=FINGERPRINT)
        ident = self.store.device(token)["account_id"]
        signals = self.risk.signals(IP, MAC, self.browser, FINGERPRINT)
        with database(self.store.path, write=True) as db:
            for _ in range(3):
                db.execute("INSERT INTO registration_network(ip,at) VALUES (?,?)", (signals.ip, self.now))
                self.risk.attempt(db, signals, self.now)
                self.risk.attempt(db, signals, self.now, failure=True)
            self.assertEqual(self.risk.score(db, signals, self.now), (60, 20, 40))
            stored = db.execute("SELECT ip FROM registration_network").fetchone()[0]
            self.assertEqual(len(stored), 64)
            self.assertNotEqual(stored, IP)
            for changes, points in (({"cores": "16"}, 20), ({"cores": "16", "depth": "32"}, 10),
                                    ({"cores": "16", "depth": "32", "touch": "yes"}, 0)):
                distant = self.risk.signals(OTHER_IP, None, None, FINGERPRINT | changes)
                self.assertEqual(self.risk.score(db, distant, self.now), (points, 0, 0))
        self.now += 61 * 86400
        self.risk.purge()
        with database(self.store.path) as db:
            for name in ("registration_attempt", "registration_network", "registration_decision"):
                self.assertEqual(db.execute(f"SELECT count(*) FROM {name}").fetchone()[0], 0)
            self.assertIsNone(db.execute("SELECT fingerprint FROM registration_device").fetchone()[0])
            self.assertEqual(self.risk.score(db, signals, self.now), (60, 0, 0))
        self.store.delete(ident)
        with database(self.store.path) as db:
            self.assertEqual(self.risk.score(db, signals, self.now), (0, 0, 0))

    def test_concurrent_signup_and_administrator_cancel(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(self.register, ("alpha", "beta")))
        self.assertEqual(sum(row["ok"] for row, _ in results), 1)
        denied = next(row for row, _ in results if not row["ok"])
        name = "allowed by admin"
        waiting, _ = self.solve(name, denied)
        self.assertEqual(waiting["retry_after"], 3600)
        self.risk.admin(waiting["case"], "cancel")
        self.assertTrue(self.register(name, case=waiting["case"])[0]["ok"])
        self.assertIn("cancel", [row["decision"] for row in self.risk.history()])

    def test_wait_does_not_shrink_when_network_and_behavior_points_expire(self):
        self.assertTrue(self.register()[0]["ok"])
        challenge, _ = self.register("second")
        wait, _ = self.solve("second", challenge)
        self.assertEqual(wait["retry_after"], 3600)
        self.now += 750
        self.reopen()
        resumed, _ = self.register("second", case=wait["case"])
        self.assertEqual(resumed["retry_after"], 2850)
        latest = self.risk.history()[0]
        self.assertEqual((latest["device"], latest["network"], latest["behavior"]), (60, 10, 0))

    def test_missing_signals_and_single_registration_exception(self):
        browser = self.risk.browser_cookie("untrusted-value")
        self.assertNotEqual(browser, "untrusted-value")
        self.assertEqual(self.risk.browser_cookie(browser), browser)
        missing = self.risk.signals("invalid", "ff:ff:ff:ff:ff:ff", None, {"browser": "firefox"})
        with database(self.store.path) as db:
            self.assertEqual(self.risk.score(db, missing, self.now), (0, 0, 0))
        self.assertTrue(self.register()[0]["ok"])
        initial, _ = self.register("second")
        self.risk.admin(initial["case"], "exception")
        self.assertTrue(self.register("second", case=initial["case"])[0]["ok"])
        self.assertFalse(self.register("third", case=initial["case"])[0]["ok"])
