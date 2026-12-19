"""Conservative focus for letterboxed frames (no object/colour rules)."""
from __future__ import annotations

import base64
import io
from collections import Counter
from dataclasses import dataclass

from PIL import Image

_LIMIT = 112
_QUIET = 22


@dataclass(frozen=True)
class FocusFrame:
    jpeg: str
    # The original screen fraction retained, for timings only.
    coverage: float


def focus_frame(jpeg: str) -> FocusFrame | None:
    """Remove near-uniform margins only if a single strong interior rectangle is present.

    Do not assume a dark background is empty. Large secondary panes/text, off-centre
    layouts, low-detail content, and ordinary full-screen scenes are left unchanged.
    """
    with Image.open(io.BytesIO(base64.b64decode(jpeg))) as src:
        w, h = src.size
        if min(w, h) < 180:
            return None
        sw = min(_LIMIT, w)
        sh = max(1, round(h * sw / w))
        small = src.convert("RGB").resize((sw, sh), Image.Resampling.BOX)
        samples = iter(small.tobytes())
        px = list(zip(samples, samples, samples))
        edge = [px[y * sw + x] for y in range(sh) for x in range(sw)
                if x < 3 or y < 3 or x >= sw - 3 or y >= sh - 3]
        buckets = Counter(tuple(v // 8 * 8 + 4 for v in p) for p in edge)
        bg, _ = buckets.most_common(1)[0]

        def visible(p: tuple[int, int, int]) -> bool:
            return max(abs(a - b) for a, b in zip(p, bg)) > _QUIET

        if sum(not visible(p) for p in edge) < 0.94 * len(edge):
            return None
        mask = [visible(p) for p in px]
        rows = [sum(mask[y * sw:(y + 1) * sw]) for y in range(sh)]
        cols = [sum(mask[x::sw]) for x in range(sw)]
        xs = [x for x, count in enumerate(cols) if count >= max(4, sh * .18)]
        ys = [y for y, count in enumerate(rows) if count >= max(4, sw * .18)]
        if not xs or not ys:
            return None
        l, r = max(0, min(xs) - 2), min(sw, max(xs) + 3)
        t, b = max(0, min(ys) - 2), min(sh, max(ys) + 3)
        rw, rh = r - l, b - t
        area = rw * rh
        coverage = area / (sw * sh)
        if not .15 <= coverage <= .76 or not rw >= .36 * sw or not rh >= .36 * sh:
            return None
        if abs(l + r - sw) > sw * .13 or abs(t + b - sh) > sh * .16:
            return None
        core = sum(sum(mask[y * sw + l:y * sw + r]) for y in range(t, b))
        edge_content = sum(rows) - core
        # A real second pane/window, or a mostly blank central image, makes a crop unsafe.
        if core / area < .30 or edge_content > max(10, sw * sh * .006):
            return None
        box = (l * w // sw, t * h // sh, (r * w + sw - 1) // sw, (b * h + sh - 1) // sh)
        focused = src.crop(box)
        # Reinstate use of the existing 896px envelope, without inventing new detail.
        focused.thumbnail((896, 896), Image.Resampling.LANCZOS)
        raw = io.BytesIO()
        focused.save(raw, "JPEG", quality=88, optimize=True)
        return FocusFrame(base64.b64encode(raw.getvalue()).decode("ascii"), round(coverage, 4))
