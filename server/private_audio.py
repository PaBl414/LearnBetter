"""Decode and transcribe account audio through pipes without plaintext work files."""

from io import BytesIO
import os
from pathlib import Path
import re
import wave

from server.document_media import AUDIO_FORMATS, RATE, SEGMENT, TOOLS
from server.document_read import DocumentError, parts

MAX_SECONDS = 20 * 60
TIMESTAMP = r"(\d\d):(\d\d):(\d\d\.\d+)"
SEGMENT_LINE = re.compile(r"\[" + TIMESTAMP + r"\s+-->\s+" + TIMESTAMP + r"\]\s*(.+)")


def seconds(hours, minutes, remainder):
    return int(hours) * 3600 + int(minutes) * 60 + float(remainder)


def wave_bytes(samples):
    buffer = BytesIO()
    with wave.open(buffer, "wb") as target:
        target.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
        target.writeframes(samples)
    return buffer.getvalue()


class PrivateAudio:
    def __init__(self, process):
        self.process = process

    def pcm(self, source, filename, active):
        try:
            from imageio_ffmpeg import get_ffmpeg_exe

            executable = get_ffmpeg_exe()
        except (ImportError, RuntimeError) as error:
            raise DocumentError("Brakuje lokalnego dekodera FFmpeg.") from error
        try:
            code, output, _ = self.process([
                executable, "-nostdin", "-v", "error", "-protocol_whitelist", "pipe",
                "-f", AUDIO_FORMATS[Path(filename).suffix.lower()], "-i", "pipe:0",
                "-map", "0:a:0", "-vn", "-ac", "1", "-ar", str(RATE), "-c:a", "pcm_s16le",
                "-t", str(MAX_SECONDS + 1), "-f", "s16le", "pipe:1",
            ], source.read_bytes(), active, seconds=45)
        except (KeyError, OSError) as error:
            raise DocumentError("Nie można przygotować odsłuchu nagrania.") from error
        if code or not 0 < len(output) <= MAX_SECONDS * RATE * 2:
            raise DocumentError("Nagranie musi zawierać dźwięk i trwać najwyżej 20 minut.")
        return output

    def decoded(self, source, filename, active=None):
        return wave_bytes(self.pcm(source, filename, active))

    def read(self, source, filename, index, language, active):
        cli = TOOLS / "whisper" / ("whisper-cli.exe" if os.name == "nt" else "whisper-cli")
        model = TOOLS / "models" / "ggml-small-q5_1.bin"
        if not (cli.is_file() and model.is_file()):
            raise DocumentError("Brakuje lokalnego programu whisper.cpp lub modelu small.")
        pcm = self.pcm(source, filename, active)
        step = SEGMENT * RATE * 2
        total = (len(pcm) + step - 1) // step
        if not 0 <= index < total:
            raise DocumentError("Brak tego fragmentu nagrania.")
        start = index * SEGMENT
        stop = min(start + SEGMENT, len(pcm) / (RATE * 2))
        try:
            code, output, _ = self.process([
                str(cli), "-m", str(model), "-f", "-", "-l", language, "-ng",
                # With stdin input, the CLI suppresses its timestamped console output unless an output base is set.
                # No file formats are requested. The transcript stays in the stdout pipe.
                "-of", os.devnull,
                "-t", str(min(4, os.cpu_count() or 1)),
            ], wave_bytes(pcm[index * step:(index + 1) * step]), active, seconds=300, memory=1600)
        except OSError as error:
            raise DocumentError("Nie można uruchomić lokalnej transkrypcji.") from error
        if code:
            raise DocumentError("Lokalna transkrypcja nie ukończyła fragmentu.")
        result = []
        for line in output.decode("utf-8", errors="replace").splitlines():
            if match := SEGMENT_LINE.fullmatch(line.strip()):
                begin = min(stop, start + seconds(*match.groups()[:3]))
                end = max(begin, min(stop, start + seconds(*match.groups()[3:6])))
                result.extend(part | {"start": begin, "end": end} for part in parts(match[7].strip(), []))
        return total, result or [{"text": "", "flags": ["no_text"], "start": start, "end": stop}]
