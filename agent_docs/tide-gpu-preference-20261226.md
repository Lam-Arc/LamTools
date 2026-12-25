# Tide Compact Windows GPU preference candidate (2026-12-26)

- Native source: Tide branch `tide/windows-gpu-preference-20261226`, commit `97675c5`. The exact prior released engine was reproduced from its original object libraries; only the modified entry point was recompiled and relinked.
- Baseline engine: `832fe5909c7da3be23bc439d02599d3cf2078050a2ea35cc9d53130b3cea49ec`.
- Candidate engine: `59eba34d21e428c62334656bdca3cf65fd3606020bb2656e758b3e3880b753e2`.
- Candidate worker: `fbe60489822bded5de721a4a6c8def3765fb6ca535e72f6db1fb4ca1ee0762bf`.
- Candidate payload is in E:/TideGPUPreference-QA-20261226/bundle. Use this payload for the next build, regenerate the new version's payload manifest; prior release manifests are immutable.
- Native PE export NvOptimusEnablement has value 1. CUDA availability is checked on the selected device (properties and memory query); UI is not forced onto a dedicated GPU. The OS/OEM may override the preference.
- 23 focused regression tests passed. Candidate staging script successfully verifies and stages the candidate engine, worker and unchanged third-party notices.
- Real isolated DesktopModels startup and streaming test on RTX 4070 SUPER: Ready 18.221 s; uncached 20,023 input tokens; first text 15.196 s; response 42; stop clean. nvidia-smi lists the actual candidate tide.exe on the NVIDIA GPU. This is a real model-runtime test, not an installed-product or hybrid-laptop acceptance.
- A mocked failure test verifies the explicit CUDA-unavailable error is actionable rather than a generic timeout. Actual unavailable-GPU behavior under vendor hybrid mode needs a laptop test. No changes to live Constant, model files or published releases.
