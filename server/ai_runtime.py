"""Run inference on localhost with a private, disposable llama.cpp process."""

import base64
from contextlib import contextmanager, suppress
from http.client import HTTPConnection
import json
import os
from pathlib import Path
from secrets import token_hex
import socket
import subprocess
from subprocess import DEVNULL, Popen, TimeoutExpired
from time import monotonic, sleep

import psutil


ASSETS = Path(__file__).resolve().parents[1] / "packaging" / "ai-tools"
TEXT = "Qwen3-4B-Q4_K_M.gguf"
VISION = "Qwen2.5-VL-3B-Instruct-Q4_K_M.gguf"
PROJECTOR = "mmproj-Qwen2.5-VL-3B-Instruct-Q8_0.gguf"
ENGINE = "llama-server.exe" if os.name == "nt" else "llama-server"


class AIError(ValueError):
    pass


class Interrupted(AIError):
    pass


def status():
    binary = ASSETS / "llama" / ENGINE
    models = ASSETS / "models"
    return {"text": binary.is_file() and (models / TEXT).is_file(),
            "vision": binary.is_file() and all((models / name).is_file() for name in (VISION, PROJECTOR)),
            "semantic": all((models / name).is_file() for name in ("e5.onnx", "e5.spm"))}


def ensure_running(active):
    if not active():
        raise Interrupted("Zadanie zostało przerwane.")


class LocalAI:
    @contextmanager
    def session(self, active, visual=False):
        if not status()["vision" if visual else "text"]:
            raise AIError("Brakuje lokalnego pakietu " + ("Qwen2.5-VL i projektora." if visual else "Qwen3 i llama.cpp."))
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        binary = ASSETS / "llama" / ENGINE
        models = ASSETS / "models"
        model = models / (VISION if visual else TEXT)
        if psutil.virtual_memory().available < model.stat().st_size + 650 * 1024**2 + (
                (models / PROJECTOR).stat().st_size if visual else 0):
            raise AIError("Za mało wolnej pamięci RAM do załadowania modelu.")
        key = token_hex(24)
        options = [str(binary), "-m", str(model), "--host", "127.0.0.1", "--port", str(port),
                   "--api-key", key, "-c", "4096", "-ngl", "0", "-np", "1",
                   "-t", str(min(4, os.cpu_count() or 1)), "--offline", "--no-webui", "--reasoning", "off"]
        if visual:
            options += ["--mmproj", str(models / PROJECTOR), "--no-mmproj-offload"]
        ensure_running(active)
        memory_limit = min(8 * 1024**3, int(psutil.virtual_memory().total * 0.6))
        try:
            process = Popen(options, stdin=DEVNULL, stdout=DEVNULL, stderr=DEVNULL,
                            creationflags=(getattr(subprocess, "CREATE_NO_WINDOW", 0)
                                           | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)),
                            env={key: value for key, value in os.environ.items() if not key.startswith("LLAMA_ARG_")})
        except OSError as error:
            raise AIError("Nie można uruchomić lokalnego silnika llama.cpp.") from error
        def working():
            ensure_running(active)
            try:
                used = psutil.Process(process.pid).memory_info()
            except psutil.NoSuchProcess as error:
                raise AIError("Proces modelu zakończył działanie.") from error
            if getattr(used, "private", used.rss) > memory_limit:
                raise AIError("Model przekroczył limit pamięci aplikacji.")
            return True

        try:
            deadline = monotonic() + 90
            while process.poll() is None and monotonic() < deadline:
                working()
                try:
                    if self.request(port, key, "/health", None, 1)[0] == 200:
                        break
                except OSError:
                    pass
                sleep(0.25)
            else:
                raise AIError("Model nie uruchomił się. Sprawdź pliki pakietu i wolną pamięć.")
            yield lambda system, prompt, **options: self.complete(port, key, working, system, prompt, **options)
        finally:
            if process.poll() is None:
                with suppress(OSError):
                    process.terminate()
                try:
                    process.wait(timeout=2)
                except TimeoutExpired:
                    process.kill()
                    process.wait()

    @staticmethod
    def request(port, key, route, payload, timeout):
        client = HTTPConnection("127.0.0.1", port, timeout=timeout)
        try:
            client.request("POST" if payload is not None else "GET", route,
                           json.dumps(payload) if payload is not None else None,
                           {"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
            response = client.getresponse()
            return response.status, response.read(2 * 1024**2)
        finally:
            client.close()

    def complete(self, port, key, active, system, prompt, *, image=None, maximum=850):
        ensure_running(active)
        content = prompt
        if image:
            url = "data:image/png;base64," + base64.b64encode(image).decode()
            content = [{"type": "text", "text": prompt}, {"type": "image_url", "image_url": {"url": url}}]
        payload = {"messages": [{"role": "system", "content": system}, {"role": "user", "content": content}],
                   "chat_template_kwargs": {"enable_thinking": False}, "temperature": 0.15,
                   "max_tokens": maximum, "stream": True, "response_format": {"type": "json_object"}}
        client = HTTPConnection("127.0.0.1", port, timeout=1.5)
        # A separate thread owns the socket so cancellation can stop a long prompt evaluation.
        from queue import Empty, SimpleQueue
        from threading import Thread

        result = SimpleQueue()

        def receive():
            try:
                client.timeout = 360
                client.request("POST", "/v1/chat/completions", json.dumps(payload),
                               {"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
                response = client.getresponse()
                if response.status != 200:
                    raise AIError("Model nie przyjął zadania. Spróbuj krótszego materiału.")
                fragments = []
                for line in response:
                    if line.strip() == b"data: [DONE]":
                        break
                    if line.startswith(b"data:"):
                        item = json.loads(line[5:])
                        if item.get("choices"):
                            delta = item["choices"][0]["delta"].get("content")
                            if delta:
                                fragments.append(delta)
                                if "}" in delta:
                                    try:
                                        completed, _ = json.JSONDecoder().raw_decode("".join(fragments).lstrip())
                                    except ValueError:
                                        continue
                                    if isinstance(completed, dict):
                                        result.put(completed)
                                        return
                result.put(json.loads("".join(fragments)))
            except (OSError, ValueError, KeyError) as error:
                result.put(error)
            finally:
                client.close()

        Thread(target=receive, name="local-inference", daemon=True).start()
        deadline = monotonic() + 360
        while monotonic() < deadline:
            ensure_running(active)
            try:
                output = result.get(timeout=0.25)
            except Empty:
                continue
            if isinstance(output, AIError):
                raise output
            if not isinstance(output, dict):
                raise AIError("Model nie zwrócił pełnej odpowiedzi w wymaganym formacie.")
            return output
        raise AIError("Przekroczono czas odpowiedzi modelu.")
