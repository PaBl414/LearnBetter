"""Measure five HTTPS clients on a disposable 100k-card library."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
from http.client import HTTPSConnection
from ipaddress import IPv4Address, IPv4Network
import math
import os
from pathlib import Path
import ssl
import sys
from tempfile import TemporaryDirectory
from threading import Barrier, Event
from time import perf_counter
from unittest.mock import patch
from urllib.parse import quote
from uuid import UUID, uuid4

from cryptography.hazmat.primitives import serialization
import psutil

from server.ai_runtime import LocalAI
from server.database import database
from server.devices import DeviceStore
from server.library import Library
from server.network import Listener
from server.service import Service
from server.studio_content import answer as assistant_answer
from http.cookies import SimpleCookie


DAY = "2026-12-05T12:00:00+00:00"
SET_COUNT = 1000
CARD_COUNT = 100
ATTEMPTS = 1_000_000
LIMITS = {"search": 300, "answer": 250, "open": 1000, "ai_answer": 500}


def build_fixture(library):
    decks = [str(UUID(int=number + 1)) for number in range(SET_COUNT)]
    with database(library.path, write=True) as db:
        db.executemany("INSERT INTO material(id,kind,title,created_at,updated_at) VALUES (?,'set',?,?,?)",
                       ((deck, f"Zestaw {index:04}", DAY, DAY) for index, deck in enumerate(decks)))
        db.executemany("INSERT INTO card(id,material_id,position,front,back) VALUES (?,?,?,?,?)",
                       ((str(UUID(int=SET_COUNT + index * CARD_COUNT + card + 1)), deck, card,
                         f"Pojęcie segment{index:04} hasło{card:02}", f"Definicja terminu {index:04}-{card:02}")
                        for index, deck in enumerate(decks) for card in range(CARD_COUNT)))
        db.execute("""INSERT INTO session(id,subject_id,mode,status,snapshot_json,started_at)
                      VALUES ('historical','owner','history','closed','{}',?)""", (DAY,))
        db.execute("""WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i+1 FROM n WHERE i<?)
            INSERT INTO attempt(id,session_id,payload_json,correct,rule_version,created_at)
            SELECT printf('historical-%07d',i),'historical','{}',i%2,'assessment-1',? FROM n""", (ATTEMPTS, DAY))
    return decks


def unpack(reply):
    status, body = reply
    if status != 200:
        raise RuntimeError(f"Unexpected status {status}: {body[:200]!r}")
    return json.loads(body)


class Client:
    def __init__(self, context, listener):
        self.connection = HTTPSConnection(str(listener.address), 8443, context=context, timeout=30)
        self.origin = listener.url
        self.cookies = SimpleCookie()

    def request(self, path, *, data=None):
        headers = {"Cookie": "; ".join(f"{key}={item.value}" for key, item in self.cookies.items())}
        if data is not None:
            headers.update({"Origin": self.origin, "Content-Type": "application/json"})
        self.connection.request("GET" if data is None else "POST", path,
                                None if data is None else json.dumps(data).encode(), headers)
        response = self.connection.getresponse()
        for key, value in response.getheaders():
            if key.lower() == "set-cookie":
                self.cookies.load(value)
        return response.status, response.read()


def authorize(store, browser, index):
    name = f"Benchmark client {index}"
    unpack(browser.request("/api/v1/pair", data={"name": name}))
    ident = next(ident for ident, _, pending, _ in store.requests() if pending == name)
    store.decide(ident, "edit")
    unpack(browser.request("/api/v1/pair/status", data={}))
    return browser


def summary(samples, limit):
    samples.sort()
    p95 = round(samples[math.ceil(0.95 * len(samples)) - 1], 2)
    return {"samples": len(samples), "p95_ms": p95, "limit_ms": limit, "passed": p95 <= limit}


def measure(kind, clients, decks, installation, repetitions=40):
    def command(revision=0):
        return {"operation_id": str(uuid4()), "base_revision": revision, "installation_id": installation}

    def operation(browser, index):
        data = None
        if kind == "search":
            path = "/api/v1/catalog?q=" + quote(f"segment{index:04}")
        elif kind == "open":
            path = "/api/v1/catalog/set/" + decks[index]
        else:
            trial = unpack(browser.request("/api/v1/exercises", data=command() | {"settings": {
                "kind": "written", "filters": {"set_id": decks[index]}, "count": 1, "direction": "front"}}))
            path = "/api/v1/exercises/" + trial["id"] + "/answer"
            data = command(1) | {"question_id": "q1", "answer": "odpowiedź"}
        start = perf_counter()
        result = unpack(browser.request(path, data=data))
        if kind == "search" and [item["id"] for item in result["items"]] != [decks[index]]:
            raise RuntimeError("Search returned an incorrect deck.")
        if kind == "open" and len(result["cards"]) != CARD_COUNT:
            raise RuntimeError("Incomplete deck.")
        return (perf_counter() - start) * 1000

    gate = Barrier(len(clients), timeout=600)

    def client(index, browser):
        for item in range(3):
            operation(browser, index + item * 5)
        gate.wait()
        return [operation(browser, index + ((item + 3) * 5) % (SET_COUNT - 5)) for item in range(repetitions)]

    with ThreadPoolExecutor(len(clients)) as pool:
        tasks = [pool.submit(client, index, browser) for index, browser in enumerate(clients)]
        return summary([sample for task in tasks for sample in task.result()], LIMITS[kind])


def ai_measure(clients, decks, installation):
    ready, stop = Event(), Event()
    started = perf_counter()

    def inference():
        with LocalAI().session(lambda: not stop.is_set()) as complete:
            loaded = perf_counter() - started
            ready.set()
            begin = perf_counter()
            reply = assistant_answer(complete, "explain", "Co odróżnia medianę od średniej?",
                                     [{"id": "benchmark", "title": "Statystyka",
                                       "excerpt": "Mediana to wartość środkowa uporządkowanych danych. "
                                                  "Średnia to suma wartości podzielona przez liczbę obserwacji."}],
                                     False, [])
            if reply["insufficient"] or not reply["sources"]:
                raise RuntimeError("The local assistant did not cite the supplied source.")
            return round(loaded, 2), round(perf_counter() - begin, 2)

    with ThreadPoolExecutor(max_workers=1) as pool:
        task = pool.submit(inference)
        try:
            if not ready.wait(95):
                raise RuntimeError(f"AI did not start: {task.exception(timeout=1)}")
            for client in clients:
                # The server expires idle HTTP connections while weights load.
                client.connection.close()
            return_value = measure("ai_answer", clients, decks, installation)
            print("ai_answer", return_value, file=sys.stderr, flush=True)
            loaded, generated = task.result(timeout=160)
        finally:
            stop.set()
        return_value.update(model_start_s=loaded, generation_s=generated)
    return return_value


def run(include_ai, measures, address):
    with (
        TemporaryDirectory(prefix="lernbetter-benchmark-", ignore_cleanup_errors=True) as directory,
        patch("server.tls.dpapi", side_effect=lambda data, **_: data),
    ):
        root = Path(directory)
        library = Library(root)
        decks = build_fixture(library)
        store = DeviceStore(root / "access.sqlite3")
        listener = Listener("Benchmark", address, IPv4Network("127.0.0.0/8"))
        service = Service(store, listener, library)
        clients = []
        try:
            certificate = service.ca.public_bytes(serialization.Encoding.PEM).decode()
            context = ssl.create_default_context(cadata=certificate)
            clients = [Client(context, listener) for _ in range(5)]
            for index, client in enumerate(clients):
                authorize(store, client, index)
            report = {"utc": datetime.now(timezone.utc).isoformat(), "ram_gib": round(psutil.virtual_memory().total / 1024**3, 2),
                      "cpu_threads": os.cpu_count(), "set_count": SET_COUNT, "card_count": SET_COUNT * CARD_COUNT,
                      "previous_attempts": ATTEMPTS, "clients": 5, "connection": "HTTPS loopback"}
            for kind in measures:
                report[kind] = measure(kind, clients, decks, library.installation_id)
                print(kind, report[kind], file=sys.stderr, flush=True)
            if include_ai:
                report["ai_answer"] = ai_measure(clients, decks, library.installation_id)
            return report
        finally:
            for client in clients:
                client.connection.close()
            service.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ai", action="store_true")
    parser.add_argument("--only", choices=["search", "answer", "open"])
    parser.add_argument("--address", type=IPv4Address, default=IPv4Address("127.0.0.1"))
    args = parser.parse_args()
    if not args.address.is_loopback:
        parser.error("--address must be loopback")
    results = run(args.ai, [args.only] if args.only else ("answer", "open", "search"), args.address)
    print(json.dumps(results, ensure_ascii=False, indent=2))
