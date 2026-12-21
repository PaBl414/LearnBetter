"""Single short-lived confirmation of reachability, independent of login."""
import secrets
from threading import Lock
from time import monotonic

class ConnectionCheck:
    def __init__(self, clock=monotonic):
        self.clock=clock
        self.lock=Lock()
        self.token=None
        self.deadline=0
        self.confirmed=False

    def begin(self):
        with self.lock:
            self.token=secrets.token_urlsafe(24)
            self.deadline=self.clock()+120
            self.confirmed=False
            return self.token

    def cancel(self, token=None):
        with self.lock:
            if token is None or token==self.token:
                self.token=None
                self.confirmed=False

    def status(self, token):
        with self.lock:
            if not self.token or token!=self.token or self.clock()>=self.deadline:
                return "expired"
            return "confirmed" if self.confirmed else "waiting"

    def confirm(self, token):
        with self.lock:
            if not self.token or token!=self.token or self.clock()>=self.deadline or self.confirmed:
                return False
            self.confirmed=True
            return True
