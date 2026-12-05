"""Pair a fresh Chromium profile against a loopback LernBetter installation."""

import argparse
import base64
from contextlib import nullcontext
from hashlib import sha256
from ipaddress import IPv4Address, IPv4Network
import os
from pathlib import Path
import socket
import ssl
import subprocess
from tempfile import TemporaryDirectory
from threading import Event, Thread
from unittest.mock import patch

from cryptography import x509
from cryptography.hazmat.primitives import serialization

from server.devices import DeviceStore
from server.network import Listener
from server.service import Service


def run(executable, address, temporary_ca):
    listener = Listener("Odbiór lokalny", address, IPv4Network("127.0.0.0/8"))
    protection = patch("server.tls.dpapi", side_effect=lambda data, **_: data) if temporary_ca else nullcontext()
    with TemporaryDirectory(prefix="lernbetter-browser-test-") as directory, protection:
        store = DeviceStore(Path(directory) / "access.sqlite3")
        service = Service(store, listener)
        done = Event()

        def approve():
            while not done.wait(0.1):
                for key, _, name, _ in store.requests():
                    if name == "Test Chromium":
                        store.decide(key, "edit")

        approval = Thread(target=approve)
        approval.start()
        try:
            pem = service.ca.public_bytes(serialization.Encoding.PEM).decode()
            context = ssl.create_default_context(cadata=pem)
            host = str(address)
            with socket.create_connection((host, 8443), timeout=3) as sock:
                with context.wrap_socket(sock, server_hostname=host) as tls:
                    leaf = x509.load_der_x509_certificate(tls.getpeercert(binary_form=True))
            key = leaf.public_key().public_bytes(serialization.Encoding.DER,
                                                 serialization.PublicFormat.SubjectPublicKeyInfo)
            pin = base64.b64encode(sha256(key).digest()).decode()
            subprocess.run(["node", str(Path(__file__).with_suffix(".mjs")), str(executable),
                            "--disable-software-rasterizer", "--in-process-gpu", "--single-process",
                            "--no-proxy-server", "--ignore-certificate-errors-spki-list=" + pin],
                           check=True, timeout=145, env=dict(os.environ, LERNBETTER_TEST_ORIGIN=listener.url))
        finally:
            done.set()
            approval.join()
            service.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("chromium", type=Path)
    parser.add_argument("--address", type=IPv4Address, default=IPv4Address("127.0.0.1"))
    parser.add_argument("--temporary-ca", action="store_true", help="Test double for DPAPI in disposable data only")
    args = parser.parse_args()
    if not args.address.is_loopback:
        parser.error("--address must be loopback")
    run(args.chromium.resolve(strict=True), args.address, args.temporary_ca)
