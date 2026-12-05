"""Run LernBetter's local audio and language-model checks on Windows."""

import argparse
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import time
from urllib import error, request
import wave


PASSAGE = (
    "Gen to odcinek DNA. Allel to wariant danego genu. "
    "Genotyp to zestaw alleli osobnika. Fenotyp to jego obserwowalne cechy. "
    "Homozygota ma dwa jednakowe allele danego genu. "
    "Heterozygota ma dwa różne allele danego genu."
)
TASKS = (
    ("explanation", "Wyjaśnij różnicę między allelem a genotypem w dwóch zdaniach."),
    ("cards", "Utwórz dokładnie pięć różnych fiszek w formacie pytanie — odpowiedź, każdą w osobnym wierszu."),
    ("paraphrase", 'Oceń zdanie „Heterozygota ma dwie odmienne wersje tego samego genu”. Odpowiedz TAK albo NIE i uzasadnij jednym zdaniem.'),
)


class ProcessMemory(ctypes.Structure):
    _fields_ = [
        ("size", wintypes.DWORD),
        ("faults", wintypes.DWORD),
        *((field, ctypes.c_size_t) for field in (
            "peak_working_set", "working_set", "peak_paged_pool", "paged_pool",
            "peak_nonpaged_pool", "nonpaged_pool", "pagefile", "peak_pagefile"
        )),
    ]


def peak_rss_mib(process):
    counters = ProcessMemory()
    counters.size = ctypes.sizeof(counters)
    get_info = ctypes.windll.psapi.GetProcessMemoryInfo
    if not get_info(wintypes.HANDLE(int(process._handle)), ctypes.byref(counters), counters.size):
        raise ctypes.WinError()
    return round(counters.peak_working_set / 1024**2, 1)


def run_command(args, output, input_text=None):
    started = time.perf_counter()
    with output.open("wb") as log:
        with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=log, stderr=subprocess.STDOUT) as process:
            process.communicate(input_text.encode("utf-8") if input_text else None, timeout=300)
            if process.returncode:
                raise RuntimeError(f"Exit {process.returncode}. See {output}")
            return {"seconds": round(time.perf_counter() - started, 2), "peak_rss_mib": peak_rss_mib(process)}


def audio_checks(root, output):
    voices = {}
    env_path = root / "piper"
    sys.path.insert(0, str(env_path))
    os.environ["PYTHONPATH"] = str(env_path)
    for name in ("darkman", "gosia"):
        model = root / f"pl_PL-{name}-medium.onnx"
        audio_file = output / f"{name}.wav"
        voices[name] = run_command(
            [sys.executable, "-X", "utf8", "-m", "piper", "-m", str(model), "-f", str(audio_file)],
            output / f"{name}.log", PASSAGE
        )
        with wave.open(str(audio_file)) as audio:
            voices[name]["audio_seconds"] = round(audio.getnframes() / audio.getframerate(), 2)

    # Repeat the same complete passage to fill the fixture as much as possible.
    audio_file = output / "asr-input.wav"
    with wave.open(str(output / "gosia.wav")) as audio:
        assert audio.getsampwidth() == 2 and audio.getnchannels() == 1
        data = audio.readframes(audio.getnframes())
        # Linear resampling to 16 kHz, the whisper.cpp input rate.
        import numpy as np
        samples = np.frombuffer(data, dtype="<i2")
        positions = np.arange(0, len(samples), audio.getframerate() / 16000)
        speech = np.interp(positions, np.arange(len(samples)), samples).astype("<i2").tobytes()
    window = 60 * 16000 * 2
    pause = bytes(16000 * 2)
    repetitions = window // len(speech + pause)
    fixture = ((speech + pause) * repetitions).ljust(window, b"\x00")
    with wave.open(str(audio_file), "wb") as audio:
        audio.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        audio.writeframes(fixture)

    asr = run_command(
        [str(root / "whisper/Release/whisper-cli.exe"), "-m", str(root / "ggml-small.bin"),
         "-f", str(audio_file), "-l", "pl", "-t", "4", "-ng", "-otxt", "-of", str(output / "transcript")],
        output / "whisper.log"
    )
    asr["reference"] = " ".join([PASSAGE] * repetitions)
    asr["transcript"] = (output / "transcript.txt").read_text(encoding="utf-8").strip()
    asr["wer_pct"] = word_error_rate(asr["reference"], asr["transcript"])
    return {"voices": voices, "whisper": asr}


def word_error_rate(reference, transcript):
    source = re.findall(r"\w+", reference.casefold())
    target = re.findall(r"\w+", transcript.casefold())
    row = list(range(len(target) + 1))
    for number, word in enumerate(source, start=1):
        next_row = [number]
        for index, recognized in enumerate(target, start=1):
            next_row.append(min(row[index] + 1, next_row[-1] + 1, row[index - 1] + (word != recognized)))
        row = next_row
    return round(row[-1] / len(source) * 100, 1)


def text_checks(root, output):
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]
    model = "Qwen3-4B-Q4_K_M.gguf"
    args = [
        str(root / "llama/llama-server.exe"), "-m", str(root / model), "-t", "4", "-c", "4096",
        "-ngl", "0", "--host", "127.0.0.1", "--port", str(port), "--parallel", "1",
        "--reasoning", "off"
    ]
    address = f"http://127.0.0.1:{port}"
    with (output / "llama.log").open("wb") as log:
        started = time.perf_counter()
        with subprocess.Popen(args, stdout=log, stderr=subprocess.STDOUT) as process:
            try:
                while True:
                    if process.poll() is not None or time.perf_counter() - started > 120:
                        raise RuntimeError("Model did not start. See llama.log")
                    try:
                        with request.urlopen(address + "/health", timeout=1):
                            startup = round(time.perf_counter() - started, 2)
                            break
                    except (OSError, error.URLError):
                        time.sleep(0.1)

                results = {}
                for name, task in TASKS:
                    prompt = (
                        "<|im_start|>system\nOdpowiedz po polsku wyłącznie na podstawie materiału.<|im_end|>\n"
                        f"<|im_start|>user\nMateriał: {PASSAGE}\nZadanie: {task}<|im_end|>\n"
                        "<|im_start|>assistant\n<think>\n\n</think>\n\n"
                    )
                    body = json.dumps({
                        "prompt": prompt, "stream": True, "temperature": 0, "n_predict": 192,
                        "cache_prompt": False, "stop": ["<|im_end|>"]
                    }).encode()
                    query = request.Request(address + "/completion", body, {"Content-Type": "application/json"})
                    began = time.perf_counter()
                    first_token = None
                    chunks = []
                    with request.urlopen(query, timeout=240) as stream:
                        for line in stream:
                            if not line.startswith(b"data:") or line.strip() == b"data: [DONE]":
                                continue
                            event = json.loads(line[5:])
                            if event.get("content"):
                                first_token = first_token or round(time.perf_counter() - began, 2)
                                chunks.append(event["content"])
                            if event.get("stop"):
                                results[name] = {
                                    "first_token_s": first_token,
                                    "total_s": round(time.perf_counter() - began, 2),
                                    "tokens_per_s": round(event["timings"]["predicted_per_second"], 2),
                                    "response": "".join(chunks).strip()
                                }
                    if name not in results:
                        raise RuntimeError(f"Missing completion timings for {name}")
                return {"startup_s": startup, "peak_rss_mib": peak_rss_mib(process), "tasks": results}
            finally:
                process.terminate()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("assets", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("check", choices=["audio", "text"])
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    check = audio_checks if args.check == "audio" else text_checks
    report = check(args.assets.resolve(), args.output.resolve())
    rendered = json.dumps(report, ensure_ascii=False, indent=2)
    (args.output / f"{args.check}.json").write_text(rendered + "\n", encoding="utf-8")
    print(rendered)


if __name__ == "__main__":
    main()
