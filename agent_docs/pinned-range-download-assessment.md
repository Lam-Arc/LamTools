# Pinned large-file range assessment

This is an isolated optimization candidate, based on `837d948951fb6c3b6ca809b47e01bf362d10ec4c`. The standard Windows self-updater, Voice Reader, and Workshop still select single-stream resume. There is no new user setting and EasyNet's existing proxy/acceleration selection does not implicitly enable segments.

The internal assessment cases explicitly select `distribution.download_file(..., resume_size=size, connections=4)` or `hf_download.acquire_speech(..., range_connections=4)`. Those are internal Python entry points, not network RPC options. Tests cover the absence of an override in both paths. A separate follow-up can select the range path for a production route that demonstrates repeatable end-to-end speedups, not just advertised byte-range support.

## Mechanics

- At least 64 MiB, with four connections at most, eight MiB per range, and only one window of outstanding ranges. A zero-byte-progress probe checks an exact one-byte 206 response, exact pinned total, identity encoding and a strong ETag.
- Each range follows the selected origin route, requests `If-Range`, and must return the exact interval, resource endpoint and strong validator. Signed CDN query changes do not themselves manufacture a representation change; cross-origin paths or ETag changes do. No writes are made for an invalid window.
- A durable, source-bound strong validator accompanies a contiguous prefix; the sidecar never stores raw URLs, signed query parameters or proxy credentials. Resume after a successful window uses the actual on-disk offset. A different mirror discards a parallel prefix before it can append. If a route stops supporting ranges, the normal one-stream response can safely replace the prefix; ordinary single-stream and legacy partial behavior are preserved.
- Progress reports committed contiguous bytes, not speculative bytes from failed requests. The whole file must still match the pinned SHA-256 and length before the normal publisher/installer may consume it.
- No desktop UI, public release, release profile or download-manager plumbing was changed.

## Evidence (Windows; local date 2026-12-19)

Controlled real HTTP loopback: 8 MiB exact payload, a 2.5 ms pause per 32 KiB write on each connection, a fresh partial each run, alternating A/B order, and final pinned digest verification. The test deliberately uses one MiB segments for the smaller fixture. Values include the HTTP requests, writes, and the existing final verification.

| Route | Single runs (s) | Four-connection runs (s) | Median (s) | HTTP requests |
|---|---|---|---|---|
| Windows updater | 0.926 / 0.910 / 0.935 | 0.348 / 0.373 / 0.382 | 0.926 → 0.373 | 1 → 9 |
| Speech transfer | 0.904 / 0.913 / 0.908 | 0.355 / 0.359 / 0.336 | 0.908 → 0.355 | 1 → 9 |

One of the nine requests is the one-byte probe. This shows the candidate helps a per-connection-constrained source; it is not an Internet benchmark or proof of whole-update/installation time.

Public-source windows, without downloading the full model or installer:

- The pinned Hugging Face mirror returned exact 206 and strong ETag for the 2,079,448,256-byte Base. Two 4 MiB paired windows returned equal bytes in one and four requests. Single: 1.930 / 2.739 s; four: 2.484 / 2.077 s. Alternating order yielded inconsistent benefit. The original Hugging Face route timed out on the test connection.
- The published Windows v0.4.0 GitHub installer returned exact 206 for a one-byte range on its 190,828,883-byte representation with a strong ETag. Later public timing attempts timed out, so no GitHub A/B gain is claimed. No v0.4.2 public package was tested.
- These small probes do not establish sustained speedup for slow/shared-CDN connections, mirror-to-mirror byte reuse, or completion of a full public installation. Production remains single stream.

Test group: `core/tests/test_pinned_ranges.py`, update check/resume/installer, speech background downloads, and GitHub market distribution. To replay the loopback benchmark with the repository's Core Python test environment active, run `python core/tests/test_pinned_ranges.py`. Public experiments were bounded by the exact range and verified equal bytes, not an unbounded benchmark against live services.
