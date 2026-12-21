"""Persistent, offline registration scoring and challenges."""

from dataclasses import dataclass
import hmac
from ipaddress import ip_address
import json
import re
import secrets
import time
from uuid import uuid4

from server.database import database
from server.registration_config import FINGERPRINT_FIELDS, POLICY


BROWSER_TOKEN = re.compile(r"[A-Za-z0-9_-]{43}\.[a-f0-9]{64}", re.ASCII)


@dataclass(frozen=True)
class Signals:
    ip: str | None
    mac: str | None
    browser: str | None
    fingerprint: dict[str, str]
    exact: str | None


class RegistrationRisk:
    def __init__(self, path, key, *, policy=POLICY, clock=time.time):
        self.path, self.key, self.policy, self.clock = path, key, policy, clock

    @staticmethod
    def install(db):
        db.executescript("""
            CREATE TABLE IF NOT EXISTS registration_device (
                account TEXT PRIMARY KEY REFERENCES account ON DELETE CASCADE,
                mac TEXT, browser TEXT, fingerprint TEXT, at INTEGER NOT NULL
            );
            CREATE INDEX IF NOT EXISTS reg_device_mac ON registration_device(mac);
            CREATE INDEX IF NOT EXISTS reg_device_browser ON registration_device(browser);
            CREATE TABLE IF NOT EXISTS registration_network (
                id INTEGER PRIMARY KEY, ip TEXT NOT NULL, at INTEGER NOT NULL
            );
            CREATE INDEX IF NOT EXISTS reg_network_lookup ON registration_network(ip, at);
            CREATE TABLE IF NOT EXISTS registration_case (
                id TEXT PRIMARY KEY, ip TEXT, mac TEXT, browser TEXT, exact TEXT,
                at INTEGER NOT NULL, touched INTEGER NOT NULL, done INTEGER NOT NULL DEFAULT 0,
                tier INTEGER NOT NULL DEFAULT 0, solved INTEGER, wait_until INTEGER,
                nonce TEXT, captcha_until INTEGER, code TEXT, code_until INTEGER,
                waived INTEGER NOT NULL DEFAULT 0, exception_until INTEGER
            );
            CREATE TABLE IF NOT EXISTS registration_assistance (
                case_id TEXT PRIMARY KEY REFERENCES registration_case ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS reg_case_browser ON registration_case(browser, done);
            CREATE INDEX IF NOT EXISTS reg_case_mac ON registration_case(mac, done);
            CREATE INDEX IF NOT EXISTS reg_case_ip ON registration_case(ip, done);
            CREATE TABLE IF NOT EXISTS registration_attempt (
                id INTEGER PRIMARY KEY, ip TEXT, mac TEXT, browser TEXT, exact TEXT,
                failure INTEGER NOT NULL, at INTEGER NOT NULL
            );
            CREATE INDEX IF NOT EXISTS reg_attempt_time ON registration_attempt(at);
            CREATE TABLE IF NOT EXISTS registration_decision (
                id INTEGER PRIMARY KEY, case_id TEXT NOT NULL, at INTEGER NOT NULL,
                decision TEXT NOT NULL, device INTEGER, network INTEGER, behavior INTEGER
            );
            CREATE INDEX IF NOT EXISTS reg_decision_time ON registration_decision(at);
            CREATE INDEX IF NOT EXISTS reg_decision_case ON registration_decision(case_id, id);
        """)

    def digest(self, scope, value):
        return hmac.digest(self.key, (scope + "\0" + value).encode(), "sha256").hex()

    def browser_cookie(self, value):
        if value and BROWSER_TOKEN.fullmatch(value):
            token, signature = value.split(".")
            if hmac.compare_digest(self.digest("browser-cookie", token), signature):
                return value
        token = secrets.token_urlsafe(32)
        return token + "." + self.digest("browser-cookie", token)

    def signals(self, ip, mac, browser, fingerprint):
        try:
            address = ip_address(ip)
            ip = self.digest("ip", str(getattr(address, "ipv4_mapped", None) or address))
        except ValueError:
            ip = None
        if mac and re.fullmatch(r"[a-f0-9]{2}(?::[a-f0-9]{2}){5}", mac.lower()):
            mac = mac.lower()
            mac = self.digest("mac", mac) if mac != "00:00:00:00:00:00" and not int(mac[:2], 16) & 1 else None
        else:
            mac = None
        fields = {}
        for field, validator in FINGERPRINT_FIELDS.items():
            value = fingerprint.get(field)
            if isinstance(value, str) and len(value) <= 64 and re.fullmatch(validator, value.lower()):
                fields[field] = self.digest("fingerprint:" + field, value.lower())
        if len(fields) < self.policy.fingerprint_min_fields:
            fields = {}
        exact = self.digest("fingerprint-exact", json.dumps(fields, sort_keys=True)) if fields else None
        browser = self.digest("browser-id", browser.split(".")[0]) if browser else None
        return Signals(ip, mac, browser, fields, exact)

    def cleanup(self, db, now):
        rules = self.policy
        db.execute("DELETE FROM registration_attempt WHERE at<=?", (now - rules.attempts_ttl,))
        db.execute("DELETE FROM registration_network WHERE at<=?", (now - rules.ip_ttl,))
        db.execute("UPDATE registration_device SET fingerprint=NULL WHERE fingerprint IS NOT NULL AND at<=?",
                   (now - rules.fingerprint_ttl,))
        db.execute("DELETE FROM registration_decision WHERE at<=?", (now - rules.audit_ttl,))
        db.execute("""DELETE FROM registration_case
            WHERE max(touched,coalesce(wait_until,0),coalesce(exception_until,0))<=?""", (now - rules.case_ttl,))
        db.execute("UPDATE registration_case SET ip=NULL WHERE ip IS NOT NULL AND touched<=?", (now - rules.ip_ttl,))

    def purge(self):
        with database(self.path, write=True) as db:
            self.cleanup(db, int(self.clock()))

    def score(self, db, signals, now):
        rules = self.policy
        device = 0
        for field, weight in (("mac", rules.mac_points), ("browser", rules.browser_points)):
            value = getattr(signals, field)
            if value and db.execute(f"SELECT 1 FROM registration_device WHERE {field}=? LIMIT 1", (value,)).fetchone():
                device += weight
        if signals.fingerprint:
            best = 0
            for (record,) in db.execute("""SELECT fingerprint FROM registration_device
                    WHERE fingerprint IS NOT NULL AND at>?""", (now - rules.fingerprint_ttl,)):
                previous = json.loads(record)
                comparable = previous.keys() & signals.fingerprint.keys()
                if len(comparable) < rules.fingerprint_min_fields:
                    continue
                matches = sum(previous[key] == signals.fingerprint[key] for key in comparable)
                best = max(best, matches * 100 // len(previous.keys() | signals.fingerprint.keys()))
                if best == 100:
                    break
            device += next((points for limit, points in rules.fingerprint_bands if best >= limit), 0)
        network = 0
        if signals.ip:
            recent = [row[0] for row in db.execute("""SELECT at FROM registration_network
                WHERE ip=? AND at>? ORDER BY at DESC LIMIT ?""",
                (signals.ip, now - max(window for window, _ in rules.ip_bands), rules.network_burst_count))]
            if recent:
                network = next((points for window, points in rules.ip_bands if now - recent[0] < window), 0)
                if len(recent) >= rules.network_burst_count and now - recent[-1] < rules.ip_bands[0][0]:
                    network += rules.network_burst_points
        attempts, failures = db.execute("""
            SELECT coalesce(sum(failure=0 AND at>?),0), coalesce(sum(failure=1),0)
            FROM registration_attempt WHERE at>? AND (browser=? OR mac=? OR
                (ip=? AND (exact=? OR (exact IS NULL AND ? IS NULL))))
        """, (now - rules.behavior_window, now - rules.attempts_ttl, signals.browser,
              signals.mac, signals.ip, signals.exact, signals.exact)).fetchone()
        behavior = next((points for count, points in rules.attempt_bands if attempts >= count), 0)
        if failures >= rules.captcha_failure_count:
            behavior += rules.captcha_failure_points
        return min(device, rules.device_cap), min(network, rules.network_cap), min(behavior, rules.behavior_cap)

    def find_case(self, db, signals, supplied):
        # A handle only continues a case when it belongs to the same client. Strong
        # identifiers outrank the network fallback used after cookies disappear.
        return db.execute("""
            SELECT * FROM registration_case WHERE done=0 AND (
                browser=? OR mac=? OR (ip=? AND (exact=? OR (exact IS NULL AND ? IS NULL))))
            ORDER BY tier DESC, coalesce(wait_until,0) DESC,
                (coalesce(browser=?,0) OR coalesce(mac=?,0)) DESC, (id=?) DESC, touched DESC LIMIT 1
        """, (signals.browser, signals.mac, signals.ip, signals.exact, signals.exact,
              signals.browser, signals.mac, supplied)).fetchone()

    @staticmethod
    def read_case(db, ident):
        return db.execute("SELECT * FROM registration_case WHERE id=?", (ident,)).fetchone()

    @staticmethod
    def attempt(db, signals, now, *, failure=False):
        db.execute("INSERT INTO registration_attempt(ip,mac,browser,exact,failure,at) VALUES (?,?,?,?,?,?)",
                   (signals.ip, signals.mac, signals.browser, signals.exact, int(failure), now))

    @staticmethod
    def audit(db, ident, now, action, score=(None, None, None)):
        if action in {"captcha", "wait", "admin"}:
            previous = db.execute("""SELECT decision,device,network,behavior FROM registration_decision
                WHERE case_id=? ORDER BY id DESC LIMIT 1""", (ident,)).fetchone()
            if previous and tuple(previous) == (action, *score):
                return
        db.execute("""INSERT INTO registration_decision(case_id,at,decision,device,network,behavior)
                   VALUES (?,?,?,?,?,?)""", (ident, now, action, *score))

    def captcha_answer(self, nonce):
        digest = bytes.fromhex(self.digest("captcha", nonce))
        alphabet = self.policy.captcha_alphabet
        return "".join(alphabet[value % len(alphabet)] for value in digest[:self.policy.captcha_length])

    def challenge(self, db, case, now, *, rotate=False):
        nonce = case["nonce"]
        if rotate or not nonce or case["captcha_until"] <= now:
            nonce = secrets.token_urlsafe(24)
            db.execute("UPDATE registration_case SET nonce=?,captcha_until=? WHERE id=?",
                       (nonce, now + self.policy.captcha_ttl, case["id"]))
        pending = db.execute("SELECT 1 FROM registration_assistance WHERE case_id=?", (case["id"],)).fetchone()
        return self.reply(case, "captcha", captcha=nonce, incorrect=rotate, assistance=bool(pending))

    def captcha_image_answer(self, nonce, browser):
        with database(self.path) as db:
            row = db.execute("""SELECT 1 FROM registration_case WHERE nonce=? AND captcha_until>?
                AND done=0 AND browser=?""", (nonce, int(self.clock()), browser)).fetchone()
        return self.captcha_answer(nonce) if row else None

    @staticmethod
    def reply(case, status, **extra):
        return {"ok": False, "status": status, "case": case["id"], **extra}

    def apply(self, db, signals, supplied, captcha, nonce, code, create, *, assistance=False):
        now = int(self.clock())
        rules = self.policy
        self.cleanup(db, now)
        case = self.find_case(db, signals, supplied)
        if not case:
            ident = uuid4().hex
            db.execute("""INSERT INTO registration_case(id,ip,mac,browser,exact,at,touched)
                VALUES (?,?,?,?,?,?,?)""",
                (ident, signals.ip, signals.mac, signals.browser, signals.exact, now, now))
            self.attempt(db, signals, now)
            case = self.read_case(db, ident)
        else:
            ident = case["id"]
            if supplied != ident:
                self.attempt(db, signals, now)
            db.execute("UPDATE registration_case SET touched=?,browser=coalesce(?,browser) WHERE id=?",
                       (now, signals.browser, ident))
        score = self.score(db, signals, now)
        tier = max(sum(score), case["tier"])
        if tier != case["tier"]:
            db.execute("UPDATE registration_case SET tier=? WHERE id=?", (tier, ident))
        exception = (case["exception_until"] or 0) > now
        if not exception and tier >= rules.admin_score and case["waived"] < tier:
            code = code.strip().upper() if code else ""
            valid = (code.isascii() and len(code) == rules.admin_code_bytes * 2 and
                     case["code"] and case["code_until"] > now and
                     hmac.compare_digest(case["code"], self.digest("admin:" + ident, code)))
            if not valid:
                self.audit(db, ident, now, "admin", score)
                return self.reply(case, "admin", incorrect=bool(code)), None
        elif not exception and tier >= rules.wait_bands[-1][0]:
            if case["solved"] is None:
                if assistance and supplied == ident and signals.browser and signals.browser == case["browser"]:
                    if db.execute("INSERT OR IGNORE INTO registration_assistance VALUES (?)", (ident,)).rowcount:
                        self.audit(db, ident, now, "assistance_requested", score)
                if not captcha or nonce != case["nonce"] or not nonce or case["captcha_until"] <= now:
                    self.audit(db, ident, now, "captcha", score)
                    return self.challenge(db, case, now), None
                expected = self.captcha_answer(nonce)
                submitted = captcha.strip().upper()
                if not submitted.isascii() or not hmac.compare_digest(submitted, expected):
                    self.attempt(db, signals, now, failure=True)
                    score = self.score(db, signals, now)
                    tier = max(sum(score), tier)
                    db.execute("UPDATE registration_case SET tier=? WHERE id=?", (tier, ident))
                    self.audit(db, ident, now, "captcha_failed", score)
                    if tier >= rules.admin_score and case["waived"] < tier:
                        return self.reply(case, "admin"), None
                    return self.challenge(db, case, now, rotate=True), None
                db.execute("UPDATE registration_case SET solved=?,nonce=NULL,captcha_until=NULL WHERE id=?", (now, ident))
                case = self.read_case(db, ident)
            delay = next((seconds for limit, seconds in rules.wait_bands if tier >= limit), 0)
            until = max(case["wait_until"] or 0, case["solved"] + delay) if case["waived"] < tier else 0
            db.execute("UPDATE registration_case SET wait_until=? WHERE id=?", (until, ident))
            if until > now:
                self.audit(db, ident, now, "wait", score)
                return self.reply(case, "wait", retry_after=until - now), None

        # Scoring, proof consumption and account creation share BEGIN IMMEDIATE.
        account, token = create(db, now)
        if not account:
            self.audit(db, ident, now, "name_unavailable", score)
            db.execute("""UPDATE registration_case SET done=1,ip=NULL,mac=NULL,browser=NULL,exact=NULL,
                code=NULL,nonce=NULL,exception_until=NULL WHERE id=?""", (ident,))
            return self.reply(case, "name_unavailable"), None
        db.execute("INSERT INTO registration_device VALUES (?,?,?,?,?)",
                   (account, signals.mac, signals.browser, json.dumps(signals.fingerprint) if signals.fingerprint else None, now))
        if signals.ip:
            db.execute("INSERT INTO registration_network(ip,at) VALUES (?,?)", (signals.ip, now))
        db.execute("""UPDATE registration_case SET done=1,ip=NULL,mac=NULL,browser=NULL,exact=NULL,
            code=NULL,nonce=NULL,exception_until=NULL WHERE id=?""", (ident,))
        self.audit(db, ident, now, "registered", score)
        return {"ok": True}, token

    def admin(self, ident, action):
        now = int(self.clock())
        with database(self.path, write=True) as db:
            self.cleanup(db, now)
            case = self.read_case(db, ident)
            if not case or case["done"]:
                raise ValueError("Ta sprawa rejestracji jest nieaktywna.")
            if action == "issue":
                if case["tier"] < self.policy.admin_score:
                    raise ValueError("Ta rejestracja nie wymaga kodu.")
                code = secrets.token_hex(self.policy.admin_code_bytes).upper()
                db.execute("UPDATE registration_case SET code=?,code_until=? WHERE id=?", (
                    self.digest("admin:" + ident, code), now + self.policy.admin_code_ttl, ident))
            elif action == "verify_captcha":
                floor = self.policy.wait_bands[-1][0]
                if (case["solved"] is not None or not floor <= case["tier"] < self.policy.admin_score or
                        not db.execute("DELETE FROM registration_assistance WHERE case_id=?", (ident,)).rowcount):
                    raise ValueError("Ta sprawa nie oczekuje na potwierdzenie CAPTCHA.")
                code = None
                delay = next(seconds for limit, seconds in self.policy.wait_bands if case["tier"] >= limit)
                until = max(case["wait_until"] or 0, now + delay) if case["waived"] < case["tier"] else 0
                db.execute("""UPDATE registration_case SET solved=?,wait_until=?,nonce=NULL,captcha_until=NULL
                    WHERE id=?""", (now, until, ident))
            elif action == "cancel":
                code = None
                db.execute("UPDATE registration_case SET waived=tier,wait_until=NULL,code=NULL WHERE id=?", (ident,))
            elif action == "exception":
                code = None
                db.execute("UPDATE registration_case SET exception_until=? WHERE id=?",
                           (now + self.policy.exception_ttl, ident))
            else:
                raise ValueError("Nieznana czynność administratora.")
            self.audit(db, ident, now, action)
            return code

    def history(self, limit=None, *, case=None):
        limit = self.policy.history_page_size if limit is None else limit
        with database(self.path) as db:
            return db.execute("""SELECT d.*,c.done,c.tier,c.wait_until FROM registration_decision d
                LEFT JOIN registration_case c ON c.id=d.case_id
                WHERE ? IS NULL OR d.case_id=? ORDER BY d.id DESC LIMIT ?""", (case, case, limit)).fetchall()
