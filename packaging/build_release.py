"""Sign and build the complete portable/offline Windows installation ZIP."""

import argparse
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZIP_STORED

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from server.backup import copy_and_hash
from server.releases import MANIFEST, SIGNATURE, payload, trusted_key


def files(folder, prefix):
    for path in sorted(folder.rglob("*")):
        relative = path.relative_to(folder)
        if path.is_file() and not path.is_symlink() and "__pycache__" not in relative.parts and path.suffix != ".pyc":
            name = prefix / relative
            yield name.as_posix(), path


def build(runtime, private_key, output, version):
    with private_key.open("rb") as stream:
        key = serialization.load_pem_private_key(stream.read(), password=None)
    if not isinstance(key, Ed25519PrivateKey) or key.public_key().public_bytes_raw() != trusted_key().public_bytes_raw():
        raise ValueError("Klucz prywatny nie odpowiada kluczowi aktualizacji LernBetter.")
    sources = {}
    for folder in ("desktop", "docs", "server", "prototype", "voices", "web/dist", "web/public",
                   "packaging/ai-tools", "packaging/media-tools", "packaging/installed"):
        sources.update(files(ROOT / folder, Path(folder)))
    sources.update(files(runtime, Path("runtime")))
    sources.update(files(ROOT / "packaging/portable", Path()))
    for name in ("LICENSE", "README.md", "packaging/trusted-update.pub",
                 "web/pair.html", "web/login.html", "web/app.html", "web/portal.css", "web/portal.js", "web/api-errors.mjs",
                 "web/INTER-LICENSE.txt", "web/KATEX-LICENSE.txt", "web/THIRD_PARTY_NOTICES.txt"):
        sources[name] = ROOT / name
    expected = {"packaging/ai-tools/models/" + name for name in (
        "Qwen3-4B-Q4_K_M.gguf", "Qwen2.5-VL-3B-Instruct-Q4_K_M.gguf",
        "mmproj-Qwen2.5-VL-3B-Instruct-Q8_0.gguf", "e5.onnx", "e5.spm")}
    expected |= {"voices/" + name for name in (
        "en_US-ljspeech-medium.onnx", "pl_PL-darkman-medium.onnx", "pl_PL-gosia-medium.onnx")}
    expected |= {"packaging/media-tools/models/ggml-small-q5_1.bin", "packaging/media-tools/tessdata/pol.traineddata",
                 "packaging/media-tools/tessdata/eng.traineddata", "packaging/ai-tools/llama/llama-server.exe",
                 "packaging/media-tools/whisper/whisper-cli.exe"}
    if not expected.issubset(sources):
        raise ValueError("Brakuje modeli, głosów lub narzędzi wymaganych do pracy offline.")
    with TemporaryDirectory(prefix=".release-", dir=output.parent) as temp:
        staging = Path(temp) / "release.zip"
        manifest = {"format": 1, "platform": "win-amd64", "version": version, "private_accounts": True, "files": {}}
        with ZipFile(staging, "w", compression=ZIP_STORED, allowZip64=True) as archive:
            for name, file in sorted(sources.items()):
                with file.open("rb") as source, archive.open(name, "w", force_zip64=True) as target:
                    digest, size = copy_and_hash(source, target)
                    manifest["files"][name] = {"sha256": digest, "size": size}
            raw = json.dumps(manifest, separators=(",", ":"), sort_keys=True).encode()
            signature = key.sign(raw)
            payload(raw, signature, trusted_key())
            archive.writestr(MANIFEST, raw)
            archive.writestr(SIGNATURE, signature)
        staging.replace(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", required=True, type=Path)
    parser.add_argument("--key", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--version", required=True)
    args = parser.parse_args()
    build(args.runtime.resolve(), args.key.resolve(), args.output.resolve(), args.version)
