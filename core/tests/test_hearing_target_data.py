"""Tests for public AISHELL-1 selection and audio verification."""

import hashlib
import io
import json
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
try:
    import hearing_target_data as target
finally:
    sys.path.pop(0)


# user:“我希望它能认出自然状态下的我”+(使用独立保留集验证目标说话人识别的数据选择)
def make_transcript():
    speakers = list(range(2, 342)) + list(range(724, 764))
    return "".join(
        f"BAC009S{s:04d}W{n:04d} synthetic {s} sentence {n}\n"
        for s in speakers
        for n in range(1, 9)
    ).encode("utf8")


def make_wav(value):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(16000)
        f.writeframes(int(value).to_bytes(2, "little", signed=True) * 8)
    return buf.getvalue()


def sha(data):
    return hashlib.sha256(data).hexdigest()


class SelectionTests(unittest.TestCase):
    def test_verified_labels(self):
        data = make_transcript()
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "transcript.txt"
            p.write_bytes(data)
            with patch.object(target, "TRANSCRIPT_SHA256", sha(data)):
                labels = target.verified_labels(p)
                self.assertEqual(labels["BAC009S0002W0001"], "synthetic2sentence1")
                p.write_bytes(data + b" ")
                with self.assertRaises(ValueError):
                    target.verified_labels(p)

    def test_selection_and_input_pin(self):
        data = make_transcript()
        rows = target._choose(data.decode("utf8"))
        digest = sha(json.dumps(rows, indent=1).encode())
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "transcript.txt"
            p.write_bytes(data)
            with (
                patch.object(target, "TRANSCRIPT_SHA256", sha(data)),
                patch.object(target, "SELECTION_SHA256", digest),
            ):
                self.assertEqual(target.select(p), rows)
                self.assertEqual(target.select(p), rows)
                p.write_bytes(data + b" ")
                with self.assertRaises(ValueError):
                    target.select(p)
        self.assertEqual(
            [sum(r["role"] == x for r in rows) for x in ("train", "dev", "reserved")],
            [96, 12, 12],
        )
        self.assertEqual(len({r["speaker"] for r in rows}), 120)
        self.assertEqual(len({u for r in rows for u in r["files"]}), 720)
        self.assertTrue(all(len(r["files"]) == 6 for r in rows))

    def test_duplicate_and_incomplete_transcript(self):
        data = make_transcript().decode()
        with self.assertRaises(ValueError):
            target._choose(data + data.splitlines()[0] + "\n")
        with self.assertRaises(ValueError):
            target._choose("\n".join(data.splitlines()[8:]))

    def test_selection_digest_is_checked(self):
        data = make_transcript()
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "transcript.txt"
            p.write_bytes(data)
            with (
                patch.object(target, "TRANSCRIPT_SHA256", sha(data)),
                patch.object(target, "SELECTION_SHA256", "0" * 64),
                self.assertRaises(ValueError),
            ):
                target.select(p)


class AudioTests(unittest.TestCase):
    def test_flat_and_native_layout_and_integrity(self):
        uid = "BAC009S0002W0001"
        rows = [{"split": "train", "speaker": "S0002", "role": "train", "files": [uid]}]
        data = make_wav(3)
        aggregate = sha(bytes.fromhex(sha(data)))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            flat = root / (uid + ".wav")
            flat.write_bytes(data)
            with (
                patch.object(target, "select", return_value=rows),
                patch.object(target, "AUDIO_SHA256", aggregate),
            ):
                self.assertEqual(
                    target.verify(root / "unused", root), (rows, {uid: sha(data)})
                )
                native = root / "train" / "S0002" / (uid + ".wav")
                native.parent.mkdir(parents=True)
                native.write_bytes(data)
                with self.assertRaises(ValueError):
                    target.verify(root / "unused", root)
                flat.unlink()
                self.assertEqual(
                    target.verify(root / "unused", root), (rows, {uid: sha(data)})
                )
                native.write_bytes(make_wav(4))
                with self.assertRaises(ValueError):
                    target.verify(root / "unused", root)
                native.unlink()
                with self.assertRaises(ValueError):
                    target.verify(root / "unused", root)

    def test_bad_and_large_wav(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "test.wav"
            for data in (b"bad", make_wav(1)[:-1], b"x" * (target.MAX_WAV_BYTES + 1)):
                p.write_bytes(data)
                with self.assertRaises(ValueError):
                    target._read_wav(p)

    def test_duplicate_audio_rejected(self):
        ids = ["BAC009S0002W0001", "BAC009S0002W0002"]
        rows = [{"split": "train", "speaker": "S0002", "role": "train", "files": ids}]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for uid in ids:
                (root / (uid + ".wav")).write_bytes(make_wav(1))
            with (
                patch.object(target, "select", return_value=rows),
                self.assertRaises(ValueError),
            ):
                target.verify(root / "unused", root)

    def test_audio_paths_rejects_unsafe_rows(self):
        uid = "BAC009S0002W0001"
        row = {"split": "train", "speaker": "S0002", "files": [uid]}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / (uid + ".wav")).write_bytes(make_wav(2))
            self.assertEqual(
                target.audio_paths([row], root), {uid: root / (uid + ".wav")}
            )
            for bad in (
                dict(row, split="../train"),
                dict(row, speaker="S0003"),
                dict(row, files=["../bad"]),
                dict(row, files=[uid, uid]),
            ):
                with self.assertRaises(ValueError):
                    target.audio_paths([bad], root)


if __name__ == "__main__":
    unittest.main()
