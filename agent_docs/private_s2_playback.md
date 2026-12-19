# Optional private S2 voice for linked narration on Windows

Sunday does not include any private voice, enrollment recording, or private
native build. A local user/administrator can explicitly register an existing
compatible S2 native build. Nothing is installed or downloaded by this route.

Put a UTF-8 JSON file at <local models folder>/voice-workshop/private-s2.json:

    {
      "version": 1,
      "id": "user_0123456789abcdef0123456789abcdef",
      "label": "Private S2",
      "runtime": "C:/your-assets/known-cuda-runtime",
      "files": {
        "native": {"path": "C:/your-assets/voice.dll", "sha256": "<sha256>"},
        "model": {"path": "C:/your-assets/voice.gguf", "sha256": "<sha256>"},
        "speaker": {"path": "C:/your-assets/voice.spk", "sha256": "<sha256>"},
        "codec": {"path": "C:/your-assets/tokenizer.gguf", "sha256": "<sha256>"}
      }
    }

Use only an owned/trusted local DLL that exposes the S2 ABI. The registration
pins the actual GGUF, 2,048-float speaker vector, prepared native DLL and Sunday
pinned Qwen codec; the CUDA folder must match Sunday's expected distributable
runtime. The user or installer writes this file, not any chat/tool parameter.
It references existing local files rather than duplicating or publishing them.

If present, the voice appears in the ordinary voice list; a linked narrator may
instead choose its ID only for that playback. Missing/tampered registration
does not fall back to other voices. Native execution uses an isolated Python
multiprocessing worker and outputs the same in-memory 24 kHz mono PCM
used by other reply playback. The final private speech packet releases the
worker before yielding control so the next application stage can use the GPU.
On the 12 GiB joint AI chain, finish/unload the vision model before asking S2
to synthesize, or the existing 3,500 MiB available-VRAM guard returns memory.
No background download, enrollment or extra Python installation is initiated.
