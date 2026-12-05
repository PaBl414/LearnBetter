# Komponenty i pochodzenie

| Komponent | Wersja lub rewizja | Informacja w dystrybucji |
|---|---|---|
| CPython x64, SQLite i Tcl/Tk | 3.12.10 / 3.49.1 / 8.6.15 | `runtime/LICENSE.txt` i pliki licencyjne Tcl/Tk |
| Python, biblioteki | 42 wersje w `packaging/requirements-win.lock` | Przypięte wersje i SHA-256 plików WHL. Licencje poszczególnych pakietów w katalogach `.dist-info` |
| Web | React 19.2.3, Router 7.12.0, TanStack Query 5.90.20, KaTeX 0.16.27, Vite 7.3.1 | Pełne wersje w `web/package-lock.json`. Informacje licencyjne zależności w `web/THIRD_PARTY_NOTICES.txt`. Wygeneruj ponownie przez `packaging/web_notices.py` po zmianie zależności |
| llama.cpp CPU x64 | b12951 / 035b8c174 | MIT, `packaging/ai-tools/LLAMA-LICENSE.txt` |
| Qwen3-4B GGUF | Q4_K_M w rewizji `bc640142c66e1fdd12af0bd68f40445458f3869b` | Apache-2.0, `packaging/ai-tools/QWEN-LICENSE.txt` |
| Qwen2.5-VL-3B GGUF i projektor | Q4_K_M i Q8_0 w rewizji `5037fcf163dd95d1e41d1974465f0898ed108ca2` | Rozbieżność opisów licencji. Patrz niżej |
| multilingual-e5-small | INT8 ONNX i XLM-R SentencePiece | MIT według karty producenta. Rewizje i skróty w `packaging/fetch_ai_models.py` |
| whisper.cpp i model small | 1.8.4 / small Q5_1 | MIT, `packaging/media-tools/WHISPER-LICENSE.txt` |
| Tesseract i języki OCR | tesserocr 2.13.0 / tessdata_fast 4.1.0 | `packaging/media-tools/TESSDATA-LICENSE.txt` |
| FFmpeg | 7.1 Essentials / imageio-ffmpeg 0.6.0 | `packaging/media-tools/FFMPEG-COPYING-GPLv3.txt`, odnośniki do kodu w katalogu narzędzi |
| Piper i trzy głosy | 1.8.0 / darkman, gosia, ljspeech medium | Kod dystrybucji Piper i karty głosów w `voices` |

Repozytorium konwersji GGUF oznacza Qwen2.5-VL-3B licencją Apache-2.0. Producent oryginalnego modelu publikuje Qwen Research License Agreement, którego zapis o zakresie wskazuje badania lub ewaluację. Pełna paczka pozostaje lokalnym artefaktem testowym. Przed publiczną dystrybucją trzeba rozstrzygnąć warunki redystrybucji wag lub zastąpić model. [Rewizja GGUF](https://huggingface.co/ggml-org/Qwen2.5-VL-3B-Instruct-GGUF/tree/5037fcf163dd95d1e41d1974465f0898ed108ca2) · [Licencja producenta modelu](https://huggingface.co/Qwen/Qwen2.5-VL-3B-Instruct/blob/main/LICENSE) · [Karta E5](https://huggingface.co/intfloat/multilingual-e5-small)

`release.json` zawiera rozmiar i SHA-256 każdego pliku w podpisanej dystrybucji. `release.sig` to podpis Ed25519 manifestu. Instalator i aktualizator sprawdzają podpis oraz zgodność plików.
