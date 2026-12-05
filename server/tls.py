"""Installation CA with keys protected by Windows DPAPI."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
import ssl
import tempfile

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID


from server.windows_keys import dpapi


def certificate_name(label):
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, label)])


def key_bytes(key):
    return key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )


def certificate(subject, issuer, key, now, lifetime):
    return (
        x509.CertificateBuilder().subject_name(subject).issuer_name(issuer)
        .public_key(key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5)).not_valid_after(now + lifetime)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
    )


def load_authority(store, now):
    with store.database() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT certificate, protected_key FROM certificate_authority WHERE id = 1").fetchone()
        if row:
            ca = x509.load_der_x509_certificate(row["certificate"])
            key = serialization.load_pem_private_key(dpapi(row["protected_key"], protect=False), password=None)
            return ca, key

        key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
        name = certificate_name("LernBetter Local CA")
        ca = (
            certificate(name, name, key, now, timedelta(days=3650))
            .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
            .add_extension(x509.KeyUsage(False, False, False, False, False, True, True, None, None), critical=True)
            .sign(key, hashes.SHA256())
        )
        db.execute(
            "INSERT INTO certificate_authority VALUES (1, ?, ?)",
            (ca.public_bytes(serialization.Encoding.DER), dpapi(key_bytes(key), protect=True)),
        )
        return ca, key


def server_tls(store, address):
    now = datetime.now(timezone.utc)
    ca, ca_key = load_authority(store, now)
    if ca.not_valid_after_utc <= now + timedelta(days=1):
        raise ValueError("Certyfikat CA wygasł lub wkrótce wygaśnie.")
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    leaf = (
        certificate(certificate_name(str(address)), ca.subject, key, now,
                    min(timedelta(days=90), ca.not_valid_after_utc - now))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.KeyUsage(True, False, True, False, False, False, False, None, None), critical=True)
        .add_extension(x509.SubjectAlternativeName([x509.IPAddress(address)]), critical=False)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
        .sign(ca_key, hashes.SHA256())
    )
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    # OpenSSL requires paths here. The temporary PEMs are deleted before the listener starts.
    with tempfile.TemporaryDirectory(prefix="lernbetter-tls-") as directory:
        folder = Path(directory)
        (folder / "leaf.pem").write_bytes(leaf.public_bytes(serialization.Encoding.PEM))
        (folder / "key.pem").write_bytes(key_bytes(key))
        context.load_cert_chain(folder / "leaf.pem", folder / "key.pem")
    return context, ca
