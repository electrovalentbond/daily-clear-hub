"""Read light numeric labels from Dot Abyss HUDs and dialogs."""

from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np


@lru_cache(maxsize=1)
def _number_glyphs():
    file = Path(__file__).with_name("images") / "numbers.png"
    atlas = cv2.imdecode(np.frombuffer(file.read_bytes(), np.uint8), cv2.IMREAD_GRAYSCALE)
    return {char: tile > 0 for char, tile in zip("0123456789/", np.hsplit(atlas, 11))}


def read_number(frame, region, *, fraction=False, cutoff=None, min_height=12, max_difference=0.24):
    x, y, width, height = region
    lightness = frame[y:y + height, x:x + width].min(axis=2)
    # 小字体抗锯齿或窗口变暗时，从本区域亮度估计前景阈值。
    threshold = 190 if cutoff is None else max(45, lightness.max() * cutoff)
    foreground = lightness >= threshold
    columns = np.pad(foreground.any(axis=0), 1)
    edges = np.flatnonzero(columns[1:] != columns[:-1])
    digits = []
    for left, right in zip(edges[::2], edges[1::2]):
        glyph = foreground[:, left:right]
        rows = np.flatnonzero(glyph.any(axis=1))
        if rows[-1] - rows[0] + 1 < min_height or right - left < 4:
            return None
        normalized = cv2.resize(glyph[rows[0]:rows[-1] + 1].astype(np.uint8), (12, 16),
                                interpolation=cv2.INTER_NEAREST) > 0
        distances = [(np.mean(normalized != mask), char) for char, mask in _number_glyphs().items()]
        difference, digit = min(distances)
        if difference > max_difference:
            return None
        digits.append(digit)
    text = "".join(digits)
    if fraction:
        current, slash, maximum = text.partition("/")
        return int(current) if slash and current.isdecimal() and maximum.isdecimal() else None
    return int(text) if text.isdecimal() else None
