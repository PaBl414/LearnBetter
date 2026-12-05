"""Verify or explicitly obtain the four offline AI assets plus the tokenizer."""

import argparse
from hashlib import file_digest, sha256
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import time
from urllib.request import Request, urlopen


FILES = (
    ("Qwen3-4B-Q4_K_M.gguf", "Qwen/Qwen3-4B-GGUF", "bc640142c66e1fdd12af0bd68f40445458f3869b",
     "Qwen3-4B-Q4_K_M.gguf", "7485fe6f11af29433bc51cab58009521f205840f5b4ae3a32fa7f92e8534fdf5"),
    ("Qwen2.5-VL-3B-Instruct-Q4_K_M.gguf", "ggml-org/Qwen2.5-VL-3B-Instruct-GGUF",
     "5037fcf163dd95d1e41d1974465f0898ed108ca2", "Qwen2.5-VL-3B-Instruct-Q4_K_M.gguf",
     "d02fe9b69ad8cadbbd228e387667af66612c44bed29ffc8eb1e7caf9ac486c12"),
    ("mmproj-Qwen2.5-VL-3B-Instruct-Q8_0.gguf", "ggml-org/Qwen2.5-VL-3B-Instruct-GGUF",
     "5037fcf163dd95d1e41d1974465f0898ed108ca2", "mmproj-Qwen2.5-VL-3B-Instruct-Q8_0.gguf",
     "980c9b2f78c04e6cff93d277ada09e768394f112d75db3b4e9dea8a69f9fb904"),
    ("e5.onnx", "intfloat/multilingual-e5-small", "6a0d452a575215f80b8f66276dd4ee5d504942c6",
     "onnx/model_qint8_avx512_vnni.onnx", "dd476dd0c2514e9b9be83aeb3853fac0763e0bdf4a71645407587d77c48a2d88"),
    ("e5.spm", "intfloat/multilingual-e5-small", "d2648e288f5fe1641aeab663a7fa6d1f0d1daff2",
     "sentencepiece.bpe.model", "cfc8146abe2a0488e9e2a0c56de7952f7c11ab059eca145a0a727afce0db2865"),
)


def matches(path, expected):
    if not path.is_file():
        return False
    with path.open("rb") as source:
        return file_digest(source, "sha256").hexdigest() == expected


def obtain(path, host_path, expected):
    path.parent.mkdir(parents=True, exist_ok=True)
    request = Request(f"https://huggingface.co/{host_path}?download=true&verify={int(time())}",
                      headers={"User-Agent": "LernBetter offline asset setup"})
    with NamedTemporaryFile(dir=path.parent, delete=False) as target:
        partial = Path(target.name)
    try:
        checksum = sha256()
        with urlopen(request, timeout=90) as response, partial.open("wb") as target:
            while chunk := response.read(1024 * 1024):
                checksum.update(chunk)
                target.write(chunk)
        if checksum.hexdigest() != expected:
            raise ValueError(f"{path.name}: suma SHA-256 jest niezgodna.")
        partial.replace(path)
    finally:
        partial.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Sprawdź lokalne pliki bez użycia sieci.")
    args = parser.parse_args()
    root = Path(__file__).resolve().parent / "ai-tools" / "models"
    success = True
    for name, repo, revision, remote, digest in FILES:
        path = root / name
        if matches(path, digest):
            print(f"OK {name}", flush=True)
        elif args.check:
            print(f"Brak pliku lub niezgodny SHA-256: {name}", flush=True)
            success = False
        else:
            print(f"Pobieranie {name}", flush=True)
            obtain(path, f"{repo}/resolve/{revision}/{remote}", digest)
    return 0 if success else 1


if __name__ == "__main__":
    raise SystemExit(main())
