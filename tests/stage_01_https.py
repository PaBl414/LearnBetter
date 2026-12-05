"""Verify HTTPS on loopback or serve a temporary certificate trial on a private IPv4 address."""

import argparse
from datetime import datetime, timedelta, timezone
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import ipaddress
from pathlib import Path
import ssl
import tempfile
from threading import Thread
from urllib.request import urlopen

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID


PROBE_PAGE = """<!doctype html>
<html lang="pl">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>LernBetter · Próba HTTPS</title>
<h1>Próba HTTPS</h1>
<p id="secure"></p>
<p id="storage"></p>
<button type="button" id="microphone">Sprawdź mikrofon</button>
<p id="audio" role="status"></p>
<p><a href="/index.html">Otwórz makiety</a></p>
<script>
document.querySelector("#secure").textContent =
  "Bezpieczny kontekst: " + (window.isSecureContext ? "tak" : "nie");
const storage = document.querySelector("#storage");
try {
  const previous = localStorage.getItem("lernbetter-lan-probe");
  localStorage.setItem("lernbetter-lan-probe", "ok");
  storage.textContent = previous ? "Pamięć działa po odświeżeniu." :
    "Odśwież stronę, aby sprawdzić pamięć.";
} catch (error) {
  storage.textContent = "Błąd pamięci: " + error.name;
}
document.querySelector("#microphone").onclick = async () => {
  const audio = document.querySelector("#audio");
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    const recorder = new MediaRecorder(stream);
    recorder.ondataavailable = ({ data }) => {
      audio.textContent = data.size > 0 ? "Nagranie działa." : "Puste nagranie.";
    };
    recorder.onstop = () => stream.getTracks().forEach(track => track.stop());
    recorder.start();
    setTimeout(() => recorder.stop(), 750);
  } catch (error) {
    audio.textContent = "Błąd mikrofonu: " + error.name;
  }
};
</script>
</html>
"""


class ProbeHandler(SimpleHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/probe":
            document = PROBE_PAGE.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(document)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(document)
            return
        super().do_GET()

    def list_directory(self, path):
        self.send_error(404)
        return None


def make_certificates(directory, address):
    now = datetime.now(timezone.utc)
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "LernBetter Stage 01 Temporary CA")])
    ca_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    server_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    def builder(subject, key):
        return (
            x509.CertificateBuilder()
            .subject_name(subject).issuer_name(ca_name).public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=5)).not_valid_after(now + timedelta(days=1))
        )

    ca = (
        builder(ca_name, ca_key)
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .sign(ca_key, hashes.SHA256())
    )
    leaf = (
        builder(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, str(address))]), server_key)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.SubjectAlternativeName([x509.IPAddress(address)]), critical=False)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .sign(ca_key, hashes.SHA256())
    )
    (directory / "trial-ca.cer").write_bytes(ca.public_bytes(serialization.Encoding.DER))
    (directory / "ca.pem").write_bytes(ca.public_bytes(serialization.Encoding.PEM))
    (directory / "server.pem").write_bytes(leaf.public_bytes(serialization.Encoding.PEM))
    (directory / "key.pem").write_bytes(server_key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ))
    print("CA SHA-256:", ca.fingerprint(hashes.SHA256()).hex(":"), flush=True)


def self_test(server, address, directory):
    worker = Thread(target=server.serve_forever)
    worker.start()
    try:
        context = ssl.create_default_context(cafile=str(directory / "ca.pem"))
        for path, snippet in {
            "/probe": "Bezpieczny kontekst", "/index.html": "LernBetter · Makiety",
            "/styles.css": "container-type", "/prototype.js": "renderScreen"
        }.items():
            with urlopen(f"https://{address}:{server.server_port}{path}", context=context, timeout=5) as response:
                if snippet not in response.read().decode("utf-8"):
                    raise RuntimeError(f"Unexpected response for {path}")
        print("TLS certificate trust, IPv4 SAN and four HTTPS responses passed.")
    finally:
        server.shutdown()
        worker.join()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lan", type=ipaddress.IPv4Address, help="Local private IPv4 for a phone trial")
    args = parser.parse_args()
    network_ranges = [ipaddress.ip_network(block) for block in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")]
    if args.lan and not any(args.lan in network for network in network_ranges):
        parser.error("--lan requires an RFC 1918 IPv4 address assigned to this computer")
    address = args.lan or ipaddress.IPv4Address("127.0.0.1")
    prototype = Path(__file__).resolve().parents[1] / "prototype"

    with tempfile.TemporaryDirectory(prefix="lernbetter-cert-") as temp:
        directory = Path(temp)
        make_certificates(directory, address)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(directory / "server.pem", directory / "key.pem")
        handler = partial(ProbeHandler, directory=prototype)
        with ThreadingHTTPServer((str(address), 8443 if args.lan else 0), handler) as server:
            server.socket = context.wrap_socket(server.socket, server_side=True)
            if args.lan:
                print("Trust file:", directory / "trial-ca.cer", flush=True)
                print(f"https://{address}:{server.server_port}/probe", flush=True)
                try:
                    server.serve_forever()
                except KeyboardInterrupt:
                    pass
            else:
                self_test(server, address, directory)


if __name__ == "__main__":
    main()
