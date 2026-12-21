"""Commit notifications shared by all clients of a library."""

import asyncio
from contextlib import contextmanager
from threading import RLock
from weakref import WeakValueDictionary


class Signal:
    def __init__(self):
        self.lock = RLock()
        self.listeners = set()
        self.version = 0

    @contextmanager
    def listen(self, callback):
        with self.lock:
            self.listeners.add(callback)
        try:
            yield
        finally:
            with self.lock:
                self.listeners.discard(callback)

    def emit(self, value=None):
        with self.lock:
            self.version += 1
            for callback in tuple(self.listeners):
                callback(value)


_signals = WeakValueDictionary()
_signals_lock = RLock()
_commits = {}


def changes_for(path):
    with _signals_lock:
        signal = _signals.get(path)
        if signal is None:
            _signals[path] = signal = Signal()
        return signal


@contextmanager
def commit_actions(connection):
    actions = set()
    _commits[id(connection)] = actions
    try:
        yield actions
    finally:
        del _commits[id(connection)]


def after_commit(connection, action):
    actions = _commits.get(id(connection))
    if actions is not None:
        actions.add(action)


class ChangeFeed:
    def __init__(self, library):
        self.library = library
        self.signal = changes_for(library.path.resolve())
        self.lock = asyncio.Lock()
        self.version = -1
        self.batch = {"seq": 0, "topics": []}

    async def read(self, observed):
        async with self.lock:
            version = self.signal.version
            if self.version != version:
                batch = await asyncio.to_thread(self.library.changes, self.batch["seq"])
                self.batch, self.version = batch, version
            if observed == self.version:
                return self.version, None
            if observed != self.version - 1:
                return self.version, {"seq": self.batch["seq"], "topics": ["all"]}
            return self.version, self.batch
