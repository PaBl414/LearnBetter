"""Install the pinned OCR language fixtures for the source CI jobs."""

from hashlib import sha256
from pathlib import Path
from urllib.request import urlopen


DIRECTORY = Path(__file__).resolve().parents[1] / "packaging" / "media-tools" / "tessdata"
SOURCE = "https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/4.1.0"
CHECKSUMS = {
    "pol": "c4476cdbc0e33d898d32345122b7be1cbf85ace15f920f06c7714756e1ef79b2",
    "eng": "7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2",
}


def main():
    DIRECTORY.mkdir(parents=True, exist_ok=True)
    for language, checksum in CHECKSUMS.items():
        name = f"{language}.traineddata"
        path = DIRECTORY / name
        exists = path.exists()
        if exists:
            data = path.read_bytes()
        else:
            with urlopen(f"{SOURCE}/{name}", timeout=30) as response:
                data = response.read(8 * 1024 * 1024)
        if sha256(data).hexdigest() != checksum:
            raise ValueError(f"OCR fixture checksum mismatch: {name}")
        if not exists:
            with path.open("xb") as target:
                target.write(data)


if __name__ == "__main__":
    main()
