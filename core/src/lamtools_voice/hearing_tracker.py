"""Local voice tracking. No audio or reference vectors leave this process."""

# user:“准确识别目标对象语音”+(复用通过实录验证的双模型追踪，注册参数仅在当前 Windows 账户解密)
import collections
import ctypes
import hashlib
import io
from bisect import bisect_left
from concurrent.futures import ThreadPoolExecutor
from statistics import median
from zipfile import BadZipFile

import numpy as np


def unit(x):
    return x / max(1e-9, np.linalg.norm(x))


def scores(m, v):
    x = np.asarray(v)
    return x @ m["owner"], x @ m["axis"] - m["bias"]


def decision(a, d):
    if (a >= 0.32 and d >= 0.045) or (a >= 0.375 and d >= -0.015):
        return "user"
    if a < 0.25 or d < 0:
        return "other"
    return "unknown"


def timeline(line, ms, end, begin):
    if not line:
        return "unknown"
    i = bisect_left(line, ms, key=lambda value: value[0])
    near = min(line[max(0, i - 1) : i + 1], key=lambda item: abs(ms - item[0]))
    return near[1] if begin <= ms <= end and abs(ms - near[0]) <= 720 else "unknown"


def protect(data, unlock=False):
    class Blob(ctypes.Structure):
        _fields_ = [("size", ctypes.c_uint32), ("ptr", ctypes.c_void_p)]

    buf = ctypes.create_string_buffer(data)
    src = Blob(len(data), ctypes.addressof(buf))
    dst = Blob()
    fn = (
        ctypes.windll.crypt32.CryptUnprotectData
        if unlock
        else ctypes.windll.crypt32.CryptProtectData
    )
    if not fn(ctypes.byref(src), None, None, None, None, 1, ctypes.byref(dst)):
        raise ctypes.WinError()
    try:
        return ctypes.string_at(dst.ptr, dst.size)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(dst.ptr))


def protected_load(file):
    try:
        archive = np.load(
            io.BytesIO(protect(file.read_bytes(), True)), allow_pickle=False
        )
        if isinstance(archive, np.lib.npyio.NpzFile):
            with archive:
                if archive.files:
                    return dict(archive)
        raise ValueError("invalid voice profile")
    except (BadZipFile, EOFError) as error:
        raise ValueError("invalid voice profile") from error


def embed(m, x):
    stream = m.create_stream()
    stream.accept_waveform(16000, x.tolist())
    stream.input_finished()
    if m.is_ready(stream):
        return unit(np.asarray(m.compute(stream), dtype="f"))


SPEAKER_MODELS = {
    "speaker-v1/speaker.onnx": "53cab20ba8f2eb2f6e2d89ecc18e88ef3222169b61b4419cbc13666744a4574b",
    "cn_common.onnx": "e6af4d4c444f3dab01d991bb9b7d5af98eb979e329f6c8880a19d5553561ed25",
}


def speaker_head(api, assets, name):
    path = assets / name
    with path.open("rb") as file:
        if hashlib.file_digest(file, "sha256").hexdigest() != SPEAKER_MODELS[name]:
            raise ValueError("voice model")
    return api.SpeakerEmbeddingExtractor(
        api.SpeakerEmbeddingExtractorConfig(str(path), 1)
    )


class Personal:
    def __init__(self, api, assets):
        self.heads = []
        self.read = []
        for i, name in enumerate(SPEAKER_MODELS):
            head = speaker_head(api, assets, name)
            # user:“准确识别目标对象语音”+(跨机重建或损坏的参数先校验，不把档案异常判成旁人)
            model = protected_load(assets / f"trial{i}.dat")
            center = protected_load(assets / f"read{i}.dat").get("center")
            bias = model.get("bias")
            for vector in (model.get("owner"), model.get("axis"), center):
                if (
                    not isinstance(vector, np.ndarray)
                    or vector.dtype.kind != "f"
                    or vector.shape != (head.dim,)
                    or not np.isfinite(vector).all()
                    or not np.isclose(np.linalg.norm(vector), 1.0, atol=0.001)
                ):
                    raise ValueError("invalid voice vector")
            if (
                not isinstance(bias, np.ndarray)
                or bias.dtype.kind != "f"
                or bias.shape != ()
                or not np.isfinite(bias)
            ):
                raise ValueError("invalid voice bias")
            self.heads.append((head, model))
            self.read.append(center)
        from .hearing_range import load

        self.range_banks = load(assets, self.read, protected_load)
        self.reset()

    def reset(self):
        self.clock = 0
        self.buf = np.empty(0, "f")
        self.points = []
        self.idx = 0

    def feed(self, x):
        self.buf = np.concatenate([self.buf, x])[-20480:]
        self.clock += len(x)
        if len(self.buf) < 12800:
            return
        mdl, profile = self.heads[self.idx % 2]
        self.idx += 1
        a, d = 0.0, 0.0
        if np.mean(self.buf**2) > 1.0e-8:
            v = embed(mdl, self.buf)
            if v is not None:
                a, d = map(float, scores(profile, v))
        self.points.append((round((self.clock - len(self.buf) / 2) / 16), a, d))

    def snapshot(self, begin, end):
        # 只读截至当前包已获得的分数，不添加静音、不等待未来包。
        pts = self.points
        result = []
        for i, (t, a, d) in enumerate(pts):
            if t < begin - 720 or t > end:
                continue
            ns = [p for p in pts[max(0, i - 2) : i + 3] if abs(t - p[0]) <= 340]
            u = median(p[1] for p in ns)
            v = median(p[2] for p in ns)
            name = decision(u, v)
            result.append((t, name))
        self.points = [p for p in pts if p[0] > end - 1550]
        return result


# user:“需考虑‘实时’模式的延迟”+(在同一原生端点内处理已到达的字，绝不等下一个包)
def stabilize(names, stamps):
    out = names.copy()
    for i in range(1, len(names) - 1):
        if (
            names[i] == "unknown"
            and names[i - 1] == names[i + 1]
            and stamps[i + 1] - stamps[i - 1] <= 500
        ):
            out[i] = names[i - 1]
    return out


# user:“准确识别目标对象语音”+(短语参考内部多数声纹，标点只辅助归属，绝不触发发送)
def endings(tokens, names, stamps):
    out = names.copy()
    for i in range(1, len(names) - 1):
        if (
            tokens[i + 1].strip() in ("。", "，", "？", "！", ",", ".", "?", "!")
            and tokens[i - 1].strip().isalnum()
            and tokens[i].strip().isalnum()
            and stamps[i] - stamps[i - 1] <= 380
            and names[i - 1] != "unknown"
        ):
            out[i] = names[i - 1]
    return out


def tagging(native, line, begin, end):
    if len(native.tokens) != len(native.timestamps) or not native.tokens:
        return [[begin, "unknown", native.text]] if native.text.strip() else []
    compact = lambda t: "".join(t.replace("▁", " ").split()).casefold()
    if compact("".join(native.tokens)) != compact(native.text):
        return [[begin, "unknown", native.text]]
    stamps = [round((native.start_time + t) * 1000) for t in native.timestamps]
    names = stabilize(
        [timeline(line, max(begin, min(ms - 200, end)), end, begin) for ms in stamps],
        stamps,
    )
    names = endings(native.tokens, names, stamps)
    start = 0
    for stop in range(len(names) + 1):
        if stop < len(names) and any(c.isalnum() for c in native.tokens[stop]):
            continue
        if 3 <= stop - start <= 9 and stamps[stop - 1] - stamps[start] <= 1400:
            votes = [
                n
                for t, n in line
                if stamps[start] - 60 <= t <= stamps[stop - 1] + 80 and n != "unknown"
            ]
            if len(votes) >= 3:
                best, num = collections.Counter(votes).most_common(1)[0]
                if num >= 0.75 * len(votes):
                    names[start:stop] = [best] * (stop - start)
        # user:“多人聊天”+(问句后的紧凑回答若只有首字滞留在前一个人，按后续连续声纹归属)
        if (
            start
            and native.tokens[start - 1].strip() in ("？", "?")
            and 3 <= stop - start <= 8
            and stamps[start + 1] - stamps[start] <= 280
            and stamps[stop - 1] - stamps[start] < 1400
            and names[start + 1] != "unknown"
            and len(set(names[start + 1 : stop])) == 1
        ):
            names[start] = names[start + 1]
        start = stop + 1
    spans = []
    for token, ms, name in zip(native.tokens, stamps, names):
        if not any(ch.isalnum() for ch in token) and spans:
            name = spans[-1][1]
        if not spans or name != spans[-1][1]:
            spans.append([ms, name, token])
        else:
            spans[-1][2] += token
    return spans


# user:“需考虑‘实时’模式的延迟”+(声纹与文字同包并行，不排队等待未来音频)
def boost(x):
    rms = np.sqrt(np.mean(x * x))
    if rms < 1e-4 or rms >= 0.035:
        return x
    return x * min(12.0, 0.035 / rms, 0.96 / max(abs(x.min()), abs(x.max())))


class Memory:
    def __init__(self):
        self.clear()

    def clear(self):
        self.centers = {}

    def observe(self, x, a, d):
        if a > 0.46 and d > 0.12:
            key = 1
        elif a < 0.33 and d < -0.15:
            key = 0
        else:
            return
        self.centers[key] = (
            unit(0.86 * self.centers[key] + 0.14 * x)
            if key in self.centers
            else x.copy()
        )

    def margin(self, x):
        return (
            float(x @ (self.centers[1] - self.centers[0]))
            if len(self.centers) == 2
            else 0.0
        )


def closest(points, ms, limit=240):
    i = bisect_left(points, ms, key=lambda p: p[0])
    if not points:
        return None
    t, s = min(points[max(0, i - 1) : i + 1], key=lambda p: abs(p[0] - ms))
    return s if abs(t - ms) <= limit else None


def resolve(old, short, long):
    if short is None:
        return old
    a, d, r, m = short
    if a >= 0.22 and r >= 0.45 and d >= -0.05:
        return "user"
    if long and long[2] >= 0.45:
        if a < 0.19 and r < 0.16 and m <= 0:
            return "other"
        if r >= 0.35 and d >= 0 and long[1] > 0.07:
            return "user"
    if d > 0.08 and a > 0.35 and (r > 0.32 or m > 0.15):
        return "user"
    if d < -0.12 and a < 0.25 and r < 0.24 and m < -0.12:
        return "other"
    if long and old == "unknown" and d > 0 and long[1] > 0.1 and long[0] > 0.4:
        return "user"
    return old


# user:“区分出 ABC 身份”+(两人快速交替时避免将后一个人的声纹提前套给前一个人)
def confirmed(points, t):
    i = bisect_left(points, t - 320, key=lambda p: p[0])
    return (
        sum(
            1
            for c, v in points[i : i + 5]
            if c <= t + 320
            and v
            and v[0] >= 0.34
            and v[1] >= -0.18
            and v[2] >= 0.28
            and v[3] >= 0.20
        )
        >= 2
    )


def refine(line, short, long, medium=()):
    interruptions = set()
    for left, mid, right in zip(short, short[1:], short[2:]):
        if right[0] - left[0] == 320 and all(
            v and v[1] < -0.20 and v[3] <= 0 for _, v in (left, mid, right)
        ):
            interruptions.update((left[0], mid[0], right[0]))
    for t in tuple(interruptions):
        for offset in (-160, 160):
            for step in (1, 2):
                flank = closest(short, t + offset * step, 40)
                if not flank or flank[1] > 0.04 or flank[3] > 0.12:
                    break
                interruptions.add(t + offset * step)
    out = []
    for t, old in line:
        v = closest(short, t)
        name = resolve(old, v, closest(long, t, 560))
        if name == "user" and v and v[0] < 0.30 and v[1] < 0 and v[2] < 0.22:
            prev = closest(short, t - 160, 90)
            nxt = closest(short, t + 160, 90)
            if prev and nxt and prev[1] < -0.08 and nxt[1] > 0.10:
                name = "unknown"
        # user:“准确识别目标对象语音”+(短时相似度快速下降时，只使用当前包前已到达的相邻证据)
        if v and name == "user" and v[0] < 0.19 and v[2] < 0.16:
            near = [closest(short, t + h, 40) for h in (-160, 160, 320)]
            if any(q and q[0] < 0.17 and q[2] < 0.12 for q in near) and v[3] == 0:
                name = "other"
        if t in interruptions:
            name = "other"
        elif (
            name != "user"
            and v
            and v[1] > -0.18
            and any(confirmed(medium, c) for c in (t - 160, t, t + 160))
        ):
            name = "user"
        out.append((t, name))
    return out


# user:“准确识别目标对象语音”+(仅在本次已到的连续声纹窗口中填补同人之间极短的未确定段)
def bridge_gaps(line):
    result = list(line)
    i = 2
    while i + 2 < len(line):
        if line[i][1] != "unknown":
            i += 1
            continue
        end = i + 1
        while end < len(line) and line[end][1] == "unknown":
            end += 1
        if end - i <= 2 and end + 1 < len(line):
            role = line[i - 1][1]
            flank = (i - 2, end, end + 1)
            if (
                role != "unknown"
                and all(line[j][1] == role for j in flank)
                and all(
                    0 < line[j][0] - line[j - 1][0] <= 160
                    for j in range(i - 1, end + 2)
                )
            ):
                for j in range(i, end):
                    result[j] = (line[j][0], role)
        i = end
    return result


class Tracker(Personal):
    _executor = None
    _pending = None

    # user:“需考虑‘实时’模式的延迟”+(边出文字边计算声纹，始终只允许一包在途)
    def _join(self):
        if self._pending is not None:
            job, self._pending = self._pending, None
            job.result()

    def submit(self, x):
        self._join()
        if self._executor is None:
            self._executor = ThreadPoolExecutor(
                max_workers=1, thread_name_prefix="hearing"
            )
        self._pending = self._executor.submit(self.feed, x)

    def reset(self):
        if self._pending is not None:
            # A new BEGIN may replace a session without a preceding END.
            # Discard its result or fault only after the last write has finished.
            self._pending.exception()
            self._pending = None
        super().reset()
        self.mem = [Memory(), Memory()]
        self.hist = np.empty(0, "f")
        self.short = []
        self.long = []
        self.medium = []
        self.range_observations = []
        self.range_changes = set()
        self.range_original = None

    def measure(self, n, i):
        raw = self.hist[-n:]
        if np.mean(raw * raw) < 1.0e-7:
            return None
        x = boost(raw)
        mdl, h = self.heads[i]
        v = embed(mdl, x)
        if v is None:
            return None
        a, d = map(float, scores(h, v))
        result = (a, d, float(v @ self.read[i]), self.mem[i].margin(v))
        if n == 51200:
            self.mem[i].observe(v, a, d)
        elif n == 10240 and self.range_banks:
            from .hearing_range import measure

            # user:“语速变化”+(只多算参照向量的点积，沿用两个模型现成的短窗)
            self.range_observations.append(
                (round(self.clock / 16) - 320, i, measure(*self.range_banks[i], v))
            )
        return result

    def feed(self, x):
        super().feed(x)
        self.hist = np.concatenate((self.hist, x))[-51200:]
        i = self.clock // 2560
        if len(self.hist) >= 10240:
            self.short.append(
                (round(self.clock / 16) - 320, self.measure(10240, i % 2))
            )
        # user:“准确识别目标对象语音”+(两个模型对同一短语交叉核实，避免一个模型自我确认)
        if len(self.hist) >= 20480 and i % 2 == 1:
            # confirmed() requires a positive margin. With either center absent
            # the margin is exactly zero. Keep the slot for the five-point vote.
            value = self.measure(20480, 1) if len(self.mem[1].centers) == 2 else None
            self.medium.append((round(self.clock / 16) - 640, value))
        if len(self.hist) >= 51200 and i % 5 == 0:
            self.long.append(
                (round(self.clock / 16) - 1600, self.measure(51200, i % 2))
            )

    def snapshot(self, begin, end):
        self._join()
        line = super().snapshot(begin, end)
        out = bridge_gaps(refine(line, self.short, self.long, self.medium))
        self.range_changes = set()
        self.range_original = None
        if self.range_observations:
            from .hearing_range import adjust

            extended = adjust(out, self.range_observations)
            self.range_changes = {
                t for (t, old), (_, new) in zip(out, extended) if old != new
            }
            if self.range_changes:
                self.range_original = out
            out = extended
            self.range_observations = [
                p for p in self.range_observations if p[0] > end - 1600
            ]
        self.medium = [p for p in self.medium if p[0] > end - 1800]
        self.short = [p for p in self.short if p[0] > end - 1600]
        self.long = [p for p in self.long if p[0] > end - 3200]
        return out
