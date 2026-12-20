# Trained built-in sunday (Windows candidate)

The new built-in ID is `sunday-trained-v1`; it is not an alias for the saved
`star` ID, a user-trained Workshop voice, or a private S2 voice. Existing saved
voice IDs are never rewritten by discovery, missing assets, or failed playback.

The checked-in Windows preset contains only the selected trained adapter,
speaker vector, and pinned provenance manifest. The model, tokenizer/codec,
training toolchain, teacher model, corpus and private voices are not bundled
with the preset. Shared pinned 1.7B Base and codec are reused when verified.
A confirmed voice-playback install transfers only missing shared model files;
Workshop setup and its dependencies are separate.

Playback downloads the release's separately pinned CUDA archive only
after the user selects setup. Status separates one-time CUDA runtime transfer
from shared-model transfer. The same pinned runtime is reused across app
updates; verified offline archive staging uses the fixed ABI+SHA filename
under the playback store's downloads directory. Reissuing identical SHA bytes under another app tag never invalidates that cache. After extraction, every
member is verified again at the time of native launch. With no sealed release
specification, unsupported Windows process or PCI-ordered CUDA device, or a
driver below the approved minimum, the new preset is unavailable. Runtime
versions are separate and are never deleted by an update. No private terminal,
credential, download URL override, or QA directory can alter this route.
`DEFAULT_APPROVED` must stay off until the exact frozen Windows build has passed
real CUDA playback, cold/warm startup, Chinese and English, long text, switching,
and clean-install/upgrade verification. Insufficient GPU memory stops playback;
a failed or absent preset does not choose a different voice mid-reply.
