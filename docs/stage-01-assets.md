# Etap 01 · Wersje zasobów do powtórzenia prób

Wersje dotyczą prototypów z 3 grudnia 2026 r. Komplet zależności instalatora 1.0 będzie ustalany wraz z wdrożeniem kolejnych etapów.

| Zasób | Wersja lub rewizja | Licencja lub pochodzenie |
|---|---|---|
| [llama.cpp Windows CPU x64](https://github.com/ggml-org/llama.cpp/releases/tag/b12951) | b12951 / 035b8c174 | MIT |
| [Qwen3-4B GGUF](https://huggingface.co/Qwen/Qwen3-4B-GGUF/tree/bc640142c66e1fdd12af0bd68f40445458f3869b) | bc640142c66e1fdd12af0bd68f40445458f3869b, Q4_K_M | Apache-2.0 |
| [whisper.cpp Windows x64](https://github.com/ggml-org/whisper.cpp/releases/tag/b5907) | b5907 | MIT |
| [Whisper small, wielojęzyczny](https://huggingface.co/ggerganov/whisper.cpp/tree/5359861c739e955e79d9a303bcbc70fb988958b1) | 5359861c739e955e79d9a303bcbc70fb988958b1 | MIT, konwersja [modelu OpenAI](https://github.com/openai/whisper#license) |
| [Piper](https://github.com/OHF-Voice/piper1-gpl/releases/tag/v1.8.0) | 1.8.0 | GPL-3.0-or-later |
| [Piper darkman](https://huggingface.co/rhasspy/piper-voices/blob/670c4b326e8dfbdbbe6c14a9c5f56d4bb93dcd05/pl/pl_PL/darkman/medium/MODEL_CARD) | medium, 670c4b326e8dfbdbbe6c14a9c5f56d4bb93dcd05 | Karta wskazuje CC0 dla danych i bazę rdh CC0 |
| [Piper gosia](https://huggingface.co/rhasspy/piper-voices/blob/670c4b326e8dfbdbbe6c14a9c5f56d4bb93dcd05/pl/pl_PL/gosia/medium/MODEL_CARD) | medium, ta sama rewizja | Karta wskazuje CC0 dla danych i bazę hifi_tts_92 |
| [ONNX Runtime](https://pypi.org/project/onnxruntime/1.26.0/) | 1.26.0 | MIT |
| [pathvalidate](https://pypi.org/project/pathvalidate/3.3.1/) | 3.3.1 | MIT |
| [FlatBuffers](https://pypi.org/project/flatbuffers/25.9.23/) | 25.9.23 | Apache-2.0 |
| [Protobuf](https://pypi.org/project/protobuf/6.33.0/) | 6.33.0 | BSD-3-Clause |
| [NumPy](https://pypi.org/project/numpy/2.3.5/) i [packaging](https://pypi.org/project/packaging/26.4/) | 2.3.5 i 26.4 | BSD-3-Clause oraz Apache-2.0 lub BSD-2-Clause |
| [cryptography](https://pypi.org/project/cryptography/50.0.2/) | 50.0.2 | Apache-2.0 lub BSD-3-Clause |
| [Chrome for Testing, Headless Shell](https://googlechromelabs.github.io/chrome-for-testing/) | 158.0.8127.107 | Narzędzie testowe z dołączonymi informacjami licencyjnymi |

Przed dołączeniem głosów do instalatora zachować karty modeli i zweryfikować warunki redystrybucji obu wag według [dokumentacji licencji Piper](https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/LICENSING.md). Zatwierdzenie głosów do prób lokalnych nie rozstrzyga warunków redystrybucji. Archiwa, wagi i binaria służące do testów nie są dołączone do kodu projektu.

## SHA-256 pobranych plików

Blok pozwala porównać pobrane kopie. Lokalne nazwy archiwów to `llama.zip`, `whisper.zip` i `chrome.zip`. Nazwy pobranych kart skrócono do `darkman-MODEL_CARD` i `gosia-MODEL_CARD`.

```text
8d16d67cab7cd6a45a90af8cb56446c02afad7e5d6f2e3741f026054607b7de8  chrome.zip
a2c89d3059a830d47fb0159973088c02ae3a4c7e56235a3abe63b9507340bdab  darkman-MODEL_CARD
255538574d6cb6d0a79a17ec8bc0d30985913b87513a01cce8bcdb6b4c44d0e2  flatbuffers-25.9.23-py2.py3-none-any.whl
1be3a9b2063867b937e64e2ec7483364a79917e157fa98c5d94b5c1fffea987b  ggml-small.bin
238bae411adb04592aedec7f297270323b6f6f4a41542232cfc1c25fb61f75a9  gosia-MODEL_CARD
512e1292b13121b480aabe3f37d1c64b35ba1839bd7ed6f66b81af3de59f0ed9  llama.zip
a26374dc7fbcaae593601086b242120e13f2310558df0991da6dd8b8fac00414  onnxruntime-1.26.0-cp312-cp312-win_amd64.whl
5263baab691f8e1af96092fa5137ee17df5bdfbd6cff1fcac4d6ef4bc2e1735f  pathvalidate-3.3.1-py3-none-any.whl
5da9bfdb05dfe15da3536859d422e605483ffa6d2b3ec2c5b9593bae6b5aa6a4  piper_tts-1.8.0-cp39-abi3-win_amd64.whl
cf757ee307e3a7c23d5d8f69934deab51683d01c1c6be376d3e13146020f1530  pl_PL-darkman-medium.onnx
1208a7d257daba8d0a421e9f55ec8210db009d785cd4f7e0b0c9936b3168f1a0  pl_PL-darkman-medium.onnx.json
d322ded1f1daffeab41bbacd43d6f62ac83a4a5d4d63a297aa39f345f506b358  pl_PL-gosia-medium.onnx
f0cc2f4f53d60274a79bf6ec9d8d17c02e188ae3c7cc170f6d308a97526c351b  pl_PL-gosia-medium.onnx.json
9a031d10f703f03768f2743a1c403af050b6ae1f3480e9c140f39c45f81b13ee  protobuf-6.33.0-cp310-abi3-win_amd64.whl
ecca07b277d943e9b9f4712856a144b857271a6b333104e511e1988e80db582b  whisper.zip
7485fe6f11af29433bc51cab58009521f205840f5b4ae3a32fa7f92e8534fdf5  Qwen3-4B-Q4_K_M.gguf
```
