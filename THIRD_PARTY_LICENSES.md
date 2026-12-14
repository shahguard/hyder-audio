# Third-Party Licenses — Hydra Voice

Hydra Voice uses only commercially safe, permissive open-source dependencies and model weights (MIT, Apache-2.0, BSD-3-Clause, PSF-2.0).

## Python Runtime & Libraries

| Package / Component | Purpose | License | Source URL | Notes |
| :--- | :--- | :--- | :--- | :--- |
| **Python 3.12** | Runtime | PSF-2.0 | https://www.python.org/ | Standard library includes `tkinter` and `ctypes` |
| **ctranslate2** (`4.9.3`) | Offline Whisper inference (`int8` CPU) | MIT | https://github.com/OpenNMT/CTranslate2 | Bundles `ctranslate2.dll`, `_ext.pyd`, and `libiomp5md.dll` (**Needs legal review**). `cudnn64_9.dll` (NVIDIA cuDNN) is excluded in `build.spec` (CPU-only v1). |
| **tokenizers** (`0.23.3`) | Whisper BPE tokenizer | Apache-2.0 | https://github.com/huggingface/tokenizers | Bundles `tokenizers.pyd` |
| **huggingface-hub** (`2.7.0`) | Model download & local cache | Apache-2.0 | https://github.com/huggingface/huggingface_hub | Standard HTTPS download (`HF_HUB_DISABLE_XET=1`; `hf_xet` excluded in `build.spec`) |
| **onnxruntime** (`1.32.0`) | ONNX inference for Silero VAD | MIT | https://github.com/microsoft/onnxruntime | Bundles `onnxruntime.dll`, `onnxruntime_providers_shared.dll`, `onnxruntime_pybind11_state.pyd` |
| **sounddevice** (`0.5.6`) | 16 kHz mono microphone capture | MIT | https://github.com/spatialaudio/python-sounddevice | Bundles PortAudio (`libportaudio64bit.dll`, MIT). **Flag:** `_sounddevice_data/portaudio-binaries/libportaudio*-asio.dll` (Steinberg ASIO SDK) is unused and excluded in `build.spec`. |
| **cffi** (`2.1.1`) / **pycparser** (`3.12`) | FFI binding for `sounddevice` | MIT / BSD-3-Clause | https://github.com/python-cffi/cffi | Bundles `_cffi_backend*.pyd` |
| **features.py** (`hydra_voice/stt/`) | Pure-NumPy Whisper log-Mel extractor | MIT | https://github.com/openai/whisper, https://github.com/guillaumekln/faster-whisper | Derivative reimplementation of OpenAI Whisper / faster-whisper STFT and Slaney Mel filterbank; original MIT header retained in file |
| **numpy** (`2.5.5`) | Audio & log-Mel feature extraction | BSD-3-Clause | https://numpy.org/ | Bundles OpenBLAS (`libscipy_openblas64_*.dll`, BSD-3-Clause) |
| **requests** (`2.34.2`) | Ollama HTTP client | Apache-2.0 | https://github.com/psf/requests | Uses `urllib3` (MIT), `charset-normalizer` (MIT), `idna` (BSD-3-Clause), `certifi` (MPL-2.0) |
| **pytest** (`9.2.0`) *(dev only)* | Unit testing | MIT | https://github.com/pytest-dev/pytest | Not bundled in release |

> **Flagged items & Packaging Exclusions:**
> - `certifi` (bundled with `requests` / `huggingface-hub`) is **MPL-2.0** (weak file-level copyleft).
> - `cudnn64_9.dll` (bundled in `ctranslate2` wheel) is **excluded** in `build.spec` (Hydra Voice v1 is CPU-only).
> - `_sounddevice_data/portaudio-binaries/libportaudio*-asio.dll` (Steinberg ASIO SDK) is **excluded** in `build.spec` so only `libportaudio64bit.dll` (MIT) is shipped.
> - `hf_xet` is disabled (`HF_HUB_DISABLE_XET=1`) and **excluded** in `build.spec`.
> - `msvcp140-*.dll` and `vcomp140-*.dll` are Microsoft Visual C++ Redistributable runtime DLLs.
> - **`libiomp5md.dll` (Needs legal review):**
>   - **What was verified:** `ctranslate2==4.9.3` (MIT) bundles `libiomp5md.dll` inside `site-packages/ctranslate2/`, and `ctranslate2-4.9.3.dist-info/` contains no separate license or notice file for `libiomp5md.dll`.
>   - **What was NOT verified:** The exact Intel redistribution agreement or build provenance of the prebuilt `libiomp5md.dll` binary shipped in the PyPI wheel.
>   - **Fallback:** If legal review requires removing `libiomp5md.dll`, `ctranslate2` can be built from source against an alternative OpenMP runtime (e.g., LLVM `libomp` under Apache-2.0 with LLVM Exception, or MSVC `vcomp140.dll`).

## Models

| Model | Purpose | License | Source URL |
| :--- | :--- | :--- | :--- |
| **Silero VAD v6.3** (`silero_vad.onnx`) | Voice Activity Detection | MIT | https://github.com/snakers4/silero-vad/releases/tag/v6.3 |
| **Whisper (`tiny` / `base` / `small` / `medium`)** (`Systran/faster-whisper-*`) | Offline STT (CTranslate2) | MIT | https://huggingface.co/Systran |
| **Qwen2.5-1.5B-Instruct** (`qwen2.5:1.5b`) | Optional local cleanup LLM (via Ollama) | Apache-2.0 | https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct |
