"""Content-addressed media and offline Piper playback cache."""

from functools import lru_cache
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from threading import RLock
import wave

from PIL import Image, ImageOps

from server.backup import media_key
from server.database import database
from server.library import Missing


MAX_MEDIA = 12 * 1024 * 1024
MAX_IMAGE_PIXELS = 32_000_000
MAX_ANIMATION_PIXELS = 48_000_000
IMAGE_FORMATS = {"image/png": "PNG", "image/jpeg": "JPEG", "image/gif": "GIF", "image/webp": "WEBP"}


def inspect_image(data, mime, *, sanitize=False):
    try:
        with Image.open(BytesIO(data), formats=[IMAGE_FORMATS[mime]]) as original:
            width, height = original.size
            frames = getattr(original, "n_frames", 1)
            if (width * height > MAX_IMAGE_PIXELS or frames > 300 or
                    frames > 1 and width * height * frames > MAX_ANIMATION_PIXELS):
                raise ValueError("Obraz przekracza dozwolony limit pikseli lub klatek.")
            for index in range(frames):
                original.seek(index)
                original.load()
            original.seek(0)
            metadata = {"exif", "xmp", "XML:com.adobe.xmp", "comment", "icc_profile", "photoshop"}
            has_metadata = bool(metadata.intersection(original.info) or getattr(original, "text", {}))
            if not sanitize or not has_metadata:
                return data
            images, durations = [], []
            for index in range(frames):
                original.seek(index)
                frame = ImageOps.exif_transpose(original)
                target = "RGB" if mime == "image/jpeg" else "RGBA"
                # A conversion may carry the source info dictionary. A blank image never does.
                fresh = Image.new(target, frame.size)
                fresh.paste(frame.convert(target))
                images.append(fresh)
                durations.append(original.info.get("duration", 100))
            options = {}
            if mime == "image/jpeg":
                options = {"quality": 92}
            if frames > 1:
                options.update(save_all=True, append_images=images[1:], duration=durations,
                               loop=original.info.get("loop", 0))
            with BytesIO() as output:
                images[0].save(output, format=IMAGE_FORMATS[mime], **options)
                encoded = output.getvalue()
            if len(encoded) > MAX_MEDIA:
                raise ValueError("Oczyszczony obraz przekracza 12 MiB. Zmniejsz go przed zapisem.")
            return encoded
    except (OSError, SyntaxError, EOFError, Image.DecompressionBombError) as error:
        raise ValueError("Nie można odczytać obrazu lub jego format jest nieprawidłowy.") from error

BUNDLED = Path(__file__).resolve().parents[1] / "voices"
PIPER_LOCK = RLock()


class Media:
    def __init__(self, library):
        self.library = library
        self.speech_lock = RLock()

    @staticmethod
    def mime(data):
        if data.startswith(b"\x89PNG\r\n\x1a\n"):
            return "image/png"
        if data.startswith(b"\xff\xd8\xff"):
            return "image/jpeg"
        if data[:6] in (b"GIF87a", b"GIF89a"):
            return "image/gif"
        if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
            return "image/webp"
        if data.startswith(b"RIFF") and data[8:12] == b"WAVE":
            return "audio/wav"
        if data.startswith(b"OggS"):
            return "audio/ogg"
        if data.startswith(b"\x1a\x45\xdf\xa3"):
            return "audio/webm"
        if data[4:8] == b"ftyp":
            return "audio/mp4"
        if data.startswith(b"ID3") or len(data) > 2 and data[0] == 255 and data[1] & 224 == 224:
            return "audio/mpeg"
        raise ValueError("Nieobsługiwany format obrazu lub nagrania.")

    @classmethod
    def check(cls, data, kind, *, sanitize=False):
        if not data or len(data) > MAX_MEDIA:
            raise ValueError("Załącznik musi być zgodny z typem i mieć najwyżej 12 MiB.")
        mime = cls.mime(data)
        if mime.split("/")[0] != kind:
            raise ValueError("Załącznik musi być zgodny z typem i mieć najwyżej 12 MiB.")

        return inspect_image(data, mime, sanitize=sanitize) if kind == "image" else data

    def upload(self, ident, data, kind):
        data = self.check(data, kind, sanitize=True)
        with database(self.library.path) as db:
            if not db.execute("SELECT 1 FROM material WHERE id=? AND kind='set' AND trashed_at IS NULL", (ident,)).fetchone():
                raise Missing("Brak dostępnego zestawu.")
        return self.library.attach_media(BytesIO(data), ident, "editor-" + kind)

    def upload_bundle(self, ident, attachments):
        if not self.library.media_secret:
            for kind, blob in attachments.values():
                self.upload(ident, blob, kind)
            return
        with self.library.media_lock:
            created = []
            try:
                with database(self.library.path, write=True) as db:
                    if not db.execute("SELECT 1 FROM material WHERE id=? AND kind='set' AND trashed_at IS NULL", (ident,)).fetchone():
                        raise Missing("Brak dostępnego zestawu.")
                    for digest, (kind, blob) in attachments.items():
                        path = self.library.media_path(digest).path
                        if not path.exists():
                            created.append(path)
                        self.library.store_media(db, BytesIO(blob), digest, len(blob))
                        db.execute("INSERT OR IGNORE INTO material_media VALUES (?,?,?)", (ident, digest, "editor-" + kind))
            except BaseException:
                for path in created:
                    path.unlink(missing_ok=True)
                raise

    def gallery(self, kind):
        with database(self.library.path) as db:
            return [row[0] for row in db.execute("""SELECT DISTINCT mm.digest FROM material_media mm JOIN material m
                ON m.id=mm.material_id WHERE mm.purpose=? AND m.trashed_at IS NULL ORDER BY mm.digest""", ("editor-" + kind,))]

    def access(self, digest, edit):
        path = self.library.media_path(digest)
        with database(self.library.path) as db:
            query = """SELECT 1 FROM material_media mm JOIN material m ON m.id=mm.material_id
                       WHERE m.trashed_at IS NULL AND mm.digest=? AND mm.purpose IN ('editor-image','editor-audio')"""
            if not edit:
                query += """ AND EXISTS (SELECT 1 FROM card_media cm JOIN card c ON c.id=cm.card_id
                            WHERE c.material_id=m.id AND c.available=1 AND cm.digest=mm.digest)"""
            if not db.execute(query, (digest,)).fetchone():
                raise Missing("Brak załącznika.")
        with path.open("rb") as stream:
            return path, self.mime(stream.read(16))

    def voices(self, language):
        voices = {}
        for directory in (BUNDLED, self.library.root / "voices"):
            for model in sorted(directory.glob(language + "_*.onnx")):
                if model.with_suffix(".onnx.json").is_file() and re.fullmatch(r"[a-zA-Z0-9_-]+", model.stem):
                    voices[model.stem] = model
        return voices

    def speech(self, text, language, preferred, speed):
        voices = self.voices(language)
        model = voices.get(preferred) if preferred else next(iter(voices.values()), None)
        if model is None:
            raise Missing("Brak lokalnego głosu dla tego języka.")
        config = model.with_suffix(".onnx.json")
        if self.library.media_secret is not None:
            return speech_bytes(model, config, text, speed)
        key = sha256((identity(model, model.stat().st_mtime_ns) + identity(config, config.stat().st_mtime_ns)
                      + text + str(speed) + "piper-1.8.0").encode()).hexdigest()
        cache = self.library.root / "speech-cache"
        cache.mkdir(exist_ok=True)
        output = cache / (key + ".wav")
        with self.speech_lock:
            if not output.is_file():
                with tempfile.TemporaryDirectory(dir=cache) as folder:
                    target = Path(folder) / "speech.wav"
                    subprocess.run([sys.executable, "-X", "utf8", "-m", "piper", "-m", str(model), "-f", str(target),
                                    "--length-scale", str(100 / speed)], input=text + "\n", encoding="utf-8",
                                   capture_output=True, check=True, timeout=60, env=None)
                    target.replace(output)
        return output


@lru_cache(maxsize=2)
def load_voice(model, model_mtime, config, config_mtime):
    from piper import PiperVoice

    return PiperVoice.load(model, config_path=config)


def speech_bytes(model, config, text, speed):
    """Keep synthesized account content in memory."""
    try:
        from piper import SynthesisConfig

        with PIPER_LOCK, BytesIO() as output:
            voice = load_voice(model, model.stat().st_mtime_ns, config, config.stat().st_mtime_ns)
            with wave.open(output, "wb") as wav:
                voice.synthesize_wav(text, wav, syn_config=SynthesisConfig(length_scale=100 / speed))
            return output.getvalue()
    except Exception as error:
        raise OSError("Lokalny silnik głosu nie wygenerował dźwięku.") from error


@lru_cache(maxsize=32)
def identity(path, mtime):
    with path.open("rb") as stream:
        from hashlib import file_digest
        return file_digest(stream, "sha256").hexdigest()
