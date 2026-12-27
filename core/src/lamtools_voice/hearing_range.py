"""Optional short-window speaker comparisons with an enrollment-only pitch bank."""

from bisect import bisect_left

import numpy as np

RATIOS = tuple(2 ** (step / 12) for step in (0, -4, 4, -2, 2))


def make_centers(head, clips, embed):
    # user:“我希望它能认出自然状态下的我”+(只在注册时合成变化，复用实时窗口的向量)
    if len(clips) < 5:
        raise ValueError("not enough clean enrollment windows")
    count = min(24, len(clips))
    selected = [
        np.asarray(clips[i], dtype=np.float32)
        for i in np.linspace(0, len(clips) - 1, count, dtype=int)
    ]
    centers = []
    for ratio in RATIOS:
        features = []
        for x in selected:
            n = round(10240 * ratio)
            if len(x) < n:
                continue
            a = (len(x) - n) // 2
            sub = x[a : a + n]
            y = np.interp(np.linspace(0, n - 1, 10240), np.arange(n), sub).astype("f")
            v = embed(head, y)
            if v is not None and np.isfinite(v).all():
                features.append(v)
        if len(features) < 5:
            raise ValueError("too few valid embeddings")
        center = np.mean(features, axis=0)
        norm = np.linalg.norm(center)
        if norm < 1e-6:
            raise ValueError("invalid center")
        centers.append(center / norm)
    return np.array(centers, dtype=np.float32)


def measure(owner, background, vector):
    x = owner @ vector
    # user:“朋友插话时，它知道那是朋友”+(比较所有背景参照，避免旁人原声被当成变调的本人)
    best_background = np.max(background @ vector)
    return tuple(
        (float(x[i]), float(x[i] - x[0]), float(x[i] - best_background))
        for i in range(1, len(RATIOS))
    )


def adjust(line, evidence):
    # Each model must support the same direction. Do not bridge a missing local sample.
    if not evidence:
        return line
    result = []
    for t, role in line:
        if role != "user":
            i = bisect_left(evidence, t - 320, key=lambda e: e[0])
            local = [r for r in evidence[i : i + 5] if r[0] <= t + 320]
            for direction in range(len(RATIOS) - 1):
                votes = []
                for ms, head, pair in local:
                    score, rise, gap = pair[direction]
                    if score >= 0.40 and rise >= 0.08 and gap >= 0.12:
                        votes.append((ms, head))
                if (
                    len(votes) >= (4 if role == "other" else 3)
                    and (
                        role != "other"
                        or any(
                            votes[j + 3][0] - votes[j][0] == 480
                            for j in range(len(votes) - 3)
                        )
                    )
                    and len({h for _, h in votes}) == 2
                    # user:“朋友插话时，它知道那是朋友”+(换人处不能只借一侧的声纹)
                    and votes[0][0] < t < votes[-1][0]
                    and any(abs(ms - t) <= 80 for ms, _ in votes)
                ):
                    role = "user"
                    break
        result.append((t, role))
    return result


FILENAME = "range-v1.dat"


def restore(values, enrolled):
    """Treat both heads as one optional unit tied to this enrollment."""
    if len(enrolled) != 2 or set(values) != {
        f"{part}{i}" for part in ("positive", "contrast", "read") for i in range(2)
    }:
        raise ValueError("incomplete range profile")
    banks = []
    for i, anchor in enumerate(enrolled):
        if not np.array_equal(values[f"read{i}"], anchor):
            raise ValueError("different enrollment")
        pair = (values[f"positive{i}"], values[f"contrast{i}"])
        for m in pair:
            if (
                not isinstance(m, np.ndarray)
                or m.shape != (len(RATIOS), len(anchor))
                or m.dtype.kind != "f"
                or not np.isfinite(m).all()
                or not np.allclose(np.linalg.norm(m, axis=1), 1, atol=0.001)
            ):
                raise ValueError("invalid range profile")
        banks.append(pair)
    return banks


def load(folder, enrolled, protected_load):
    path = folder / FILENAME
    try:
        if not path.is_file() or path.stat().st_size > 128 * 1024:
            return None
        return restore(protected_load(path), enrolled)
    except (OSError, ValueError, TypeError, KeyError, RuntimeError, OverflowError):
        return None


def mark_uncertain(metadata, changes, original=None):
    # Do not advertise an inferred pitch match as a direct, corroborated voice.
    if not changes:
        return metadata
    spans = metadata["spans"]
    prior = None
    if original is not None:
        prior = [s["role"] for s in original["spans"] for _ in s["text"]]
    offset = 0
    out = []
    for i, span in enumerate(spans):
        end = spans[i + 1]["start_ms"] if i + 1 < len(spans) else metadata["end_ms"]
        stop = offset + len(span["text"])
        changed = prior is not None and any(w != "user" for w in prior[offset:stop])
        offset = stop
        if span["role"] == "user" and (
            changed or any(span["start_ms"] - 280 <= t < end - 120 for t in changes)
        ):
            span = dict(span, confidence="low")
        out.append(span)
    return dict(metadata, spans=out)
