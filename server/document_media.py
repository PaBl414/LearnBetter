"""Local OCR, decoding and transcription of document media."""

import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from threading import Lock
import wave

from server.document_read import DocumentError, parts

TOOLS = Path(__file__).resolve().parents[1] / "packaging" / "media-tools"
AUDIO_FORMATS = {".wav": "wav", ".mp3": "mp3", ".m4a": "mov", ".webm": "matroska"}
RATE = 16000
SEGMENT = 30
MAX_SECONDS = 7200


def image_file(path):
    from PIL import Image, ImageOps, UnidentifiedImageError

    try:
        with Image.open(path, formats=["JPEG", "PNG", "WEBP"]) as image:
            if image.width * image.height > 32_000_000 or getattr(image, "n_frames", 1) != 1:
                raise DocumentError("Zdjęcie musi mieć jedną klatkę i najwyżej 32 megapiksele.")
            image.thumbnail((2400, 2400))
            return ImageOps.exif_transpose(image).convert("RGB")
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as error:
        raise DocumentError("Nie można odczytać zdjęcia.") from error


def transform(image, options):
    if options.get("crop"):
        x, y, width, height = options["crop"]
        box = (round(image.width * x / 100), round(image.height * y / 100),
               round(image.width * (x + width) / 100), round(image.height * (y + height) / 100))
        if box[2] <= box[0] or box[3] <= box[1]:
            raise DocumentError("Wybrany wycinek jest zbyt mały.")
        image = image.crop(box)
    if options.get("rotation"):
        image = image.rotate(-options["rotation"], expand=True)
    return image


def ocr(image, options, inherited=()):
    language = options.get("language", "auto")
    tess_language = {"auto": "pol+eng", "pl": "pol", "en": "eng"}[language]
    try:
        from tesserocr import PyTessBaseAPI

        with PyTessBaseAPI(path=str(TOOLS / "tessdata"), lang=tess_language) as engine:
            engine.SetImage(transform(image, options))
            value = engine.GetUTF8Text().strip()
            confidence = engine.MeanTextConf()
    except (ImportError, RuntimeError) as error:
        raise DocumentError("Nie można uruchomić lokalnego OCR. Sprawdź pakiet Tesseract.") from error
    flags = list(dict.fromkeys([*inherited, "visual", "ocr"]))
    if not value and "no_text" not in flags:
        flags.append("no_text")
    if confidence < 65:
        flags.append("low_confidence")
    metadata = {key: options[key] for key in ("rotation", "crop", "language") if key in options}
    return [part | metadata | {"confidence": confidence} for part in parts(value, flags)]


def local_command(args, timeout, message, active=None):
    try:
        with TemporaryDirectory() as work:
            with (Path(work) / "output").open("w+b") as output:
                with subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=output, stderr=output,
                                      creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as process:
                    try:
                        if active is None:
                            code = process.wait(timeout=timeout)
                        else:
                            for _ in range(timeout * 2):
                                try:
                                    code = process.wait(timeout=0.5)
                                    break
                                except subprocess.TimeoutExpired:
                                    if not active():
                                        raise DocumentError("Przerwano odczyt audio.")
                            else:
                                raise DocumentError(message)
                    finally:
                        if process.poll() is None:
                            process.kill()
                            process.wait()
                    if code:
                        raise DocumentError(message)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise DocumentError(message) from error


class Audio:
    def __init__(self, root):
        self.root = Path(root) / "audio-derived"
        self.lock = Lock()

    def decoded(self, source, filename, active=None):
        target = self.root / (source.name + ".wav")
        with self.lock:
            if target.is_file():
                return target
            try:
                from imageio_ffmpeg import get_ffmpeg_exe

                executable = get_ffmpeg_exe()
                self.root.mkdir(parents=True, exist_ok=True)
                if shutil.disk_usage(self.root).free < (MAX_SECONDS + 1) * RATE * 2 + 64 * 1024**2:
                    raise DocumentError("Za mało wolnego miejsca na przetworzenie audio.")
                with TemporaryDirectory(dir=self.root) as work:
                    temporary = Path(work) / "audio.wav"
                    local_command([executable, "-nostdin", "-v", "error", "-protocol_whitelist", "file,pipe",
                                   "-f", AUDIO_FORMATS[Path(filename).suffix.lower()], "-i", str(source),
                                   "-map", "0:a:0", "-vn", "-ac", "1", "-ar", str(RATE), "-c:a", "pcm_s16le",
                                   "-t", str(MAX_SECONDS + 1), str(temporary)], 90,
                                  "Nie można odkodować dźwięku w tym pliku.", active)
                    with wave.open(str(temporary), "rb") as audio:
                        if not 0 < audio.getnframes() <= MAX_SECONDS * RATE:
                            raise DocumentError("Audio musi zawierać dźwięk i trwać najwyżej 2 godziny.")
                    temporary.replace(target)
            except (ImportError, RuntimeError, OSError, EOFError, wave.Error) as error:
                raise DocumentError("Nie można przygotować lokalnego odsłuchu audio.") from error
        return target

    def read(self, source, filename, index, language, active):
        decoded = self.decoded(source, filename, active)
        cli = TOOLS / "whisper" / ("whisper-cli.exe" if os.name == "nt" else "whisper-cli")
        model = TOOLS / "models" / "ggml-small-q5_1.bin"
        if not (cli.is_file() and model.is_file()):
            raise DocumentError("Brakuje lokalnego pakietu whisper.cpp lub modelu small.")
        try:
            with TemporaryDirectory() as work, wave.open(str(decoded), "rb") as audio:
                start = index * SEGMENT
                frames = audio.getnframes()
                stop = min(start + SEGMENT, frames / RATE)
                total = (frames + SEGMENT * RATE - 1) // (SEGMENT * RATE)
                chunk, output = Path(work) / "segment.wav", Path(work) / "transcript"
                audio.setpos(start * RATE)
                with wave.open(str(chunk), "wb") as target:
                    target.setparams(audio.getparams())
                    target.writeframes(audio.readframes(SEGMENT * RATE))
                local_command([str(cli), "-m", str(model), "-f", str(chunk), "-l", language,
                               "-oj", "-of", str(output), "-ng", "-t", str(min(4, os.cpu_count() or 1))],
                              300, "Lokalna transkrypcja nie ukończyła segmentu.", active)
                segments = json.loads(output.with_suffix(".json").read_text(encoding="utf-8"))["transcription"]
                result = []
                for segment in segments:
                    value = segment["text"].strip()
                    if not value:
                        continue
                    offsets = segment["offsets"]
                    begin = min(stop, start + max(0, offsets["from"]) / 1000)
                    end = min(stop, start + max(offsets["from"], offsets["to"]) / 1000)
                    result.extend(part | {"start": begin, "end": end} for part in parts(value, []))
                return total, result or [{"text": "", "flags": ["no_text"], "start": start, "end": stop}]
        except (OSError, EOFError, wave.Error, KeyError, TypeError, json.JSONDecodeError) as error:
            raise DocumentError("Nie można odczytać lokalnej transkrypcji.") from error
