# Offline AI assets

- [llama.cpp Windows CPU x64 b12951](https://github.com/ggml-org/llama.cpp/releases/tag/b12951). Distribution archive SHA-256 `512e1292b13121b480aabe3f37d1c64b35ba1839bd7ed6f66b81af3de59f0ed9`.
- [Qwen3-4B GGUF](https://huggingface.co/Qwen/Qwen3-4B-GGUF/tree/bc640142c66e1fdd12af0bd68f40445458f3869b), Q4_K_M.
- [Qwen2.5-VL-3B-Instruct GGUF](https://huggingface.co/ggml-org/Qwen2.5-VL-3B-Instruct-GGUF/tree/5037fcf163dd95d1e41d1974465f0898ed108ca2), Q4_K_M with the matching Q8_0 projector.
- [multilingual-e5-small](https://huggingface.co/intfloat/multilingual-e5-small), ONNX INT8 and the original XLM-R SentencePiece vocabulary. The model card identifies the license as MIT.

The update script pins upstream revisions and verifies SHA-256 before moving a downloaded asset into place. Run it explicitly when preparing an offline copy. The LernBetter server loads only the packaged files. It does not retrieve models automatically.
