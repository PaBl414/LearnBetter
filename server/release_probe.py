"""Migrate a disposable account generation and verify the actual HTTP service."""

import argparse
from dataclasses import replace
from http.client import HTTPConnection
from pathlib import Path
import socket
import sys

from server.account_backup import inspect_accounts
from server.accounts import Accounts
from server.diagnostics import probe_cipher
from server.network import LOCAL
from server.service import Service


def check_libraries(path,key):
    """Only on a disposable generation: migrate and read, without network or key files."""
    from hashlib import sha256
    from server.database import database,forget_private_database
    accounts=None
    samples=0
    try:
        accounts=Accounts(path,key=key)
        for ident in accounts.initialized_accounts():
            library=accounts.library(ident)
            with database(library.path,snapshot=True) as db:
                db.execute("SELECT id,kind FROM material LIMIT 1").fetchall()
                db.execute("SELECT id FROM card LIMIT 1").fetchall()
                row=db.execute("SELECT digest FROM quota_ref WHERE bytes>0 LIMIT 1").fetchone()
            if row:
                if sha256(library.media_path(row[0]).read_bytes()).hexdigest()!=row[0]:
                    raise ValueError("Próbka załącznika nie przechodzi kontroli.")
                samples+=1
        inspect_accounts(path,key,accounts.initialized_accounts())
        return {"startup":"ok","samples":samples}
    finally:
        if accounts:
            for library in accounts.libraries.values():
                forget_private_database(library.path)
        for library_path in path.glob("accounts/*/library.sqlite3"):
            forget_private_database(library_path)
        forget_private_database(path/"accounts.sqlite3")


def check(path, key):
    if len(key) != 32:
        raise ValueError("Brak klucza kopii używanej do migracji.")
    probe_cipher()
    accounts = Accounts(path, key=key)
    for ident in accounts.initialized_accounts():
        accounts.library(ident)
    inspect_accounts(path, key, accounts.initialized_accounts())
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as reserved:
        option = getattr(socket, "SO_EXCLUSIVEADDRUSE", socket.SO_REUSEADDR)
        reserved.setsockopt(socket.SOL_SOCKET, option, 1)
        reserved.bind((str(LOCAL.address), 0))
        reserved.listen(128)
        listener = replace(LOCAL, port=reserved.getsockname()[1])
        service = Service(accounts, listener, sock=reserved)
        try:
            request = HTTPConnection(str(listener.address), listener.port, timeout=10)
            try:
                request.request("GET", "/api/v1/capabilities")
                response = request.getresponse()
                if response.status != 200 or not response.read():
                    raise RuntimeError("Nowa wersja nie przeszła próbnego uruchomienia HTTP.")
            finally:
                request.close()
        finally:
            service.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path)
    check(parser.parse_args().data, sys.stdin.buffer.read(33))
