"""Local recognition of the three tavern phases on the 1280×720 game client."""

from dataclasses import dataclass
from functools import lru_cache

import cv2
import numpy as np

from .claims import _gold_button
from .common import template


CATEGORIES = ("food", "service", "drink")
ROOM_COLUMNS = (190, 495, 800)
ROOM_ROWS = (36, 181, 325)
ROOMS = tuple((x, y) for y in ROOM_ROWS for x in ROOM_COLUMNS)
ROUND_MARKERS = ((95, 46), (139, 64), (156, 109), (138, 153), (95, 174))
CARD_CENTERS = (433, 642, 852)
SKILL_CARD_CENTERS = (458, 642, 824)
NEXT_REGION = (1108, 621, 145, 58)
DECIDE_REGION = NEXT_REGION
BACK_REGION = (951, 621, 145, 58)


@dataclass(frozen=True)
class Card:
    category: str
    percent: int
    box: tuple[int, int, int, int]
    floor: int | None = None

    @property
    def targets(self):
        if self.percent == 5:
            return frozenset(range(len(ROOMS)))
        if self.percent in (10, 20) and self.floor in (1, 2, 3):
            start = (len(ROOM_ROWS) - self.floor) * len(ROOM_COLUMNS)
            return frozenset(range(start, start + len(ROOM_COLUMNS)))
        return None


@dataclass(frozen=True)
class Board:
    """Only the chosen card is required after selection. Projected buffs may be unreadable."""

    turn: int
    phase: str
    cards: tuple[Card | None, ...]
    cells: tuple[frozenset[str], ...] | None
    selected: int | None = None
    preview_targets: frozenset[int] = frozenset()
    available: frozenset[int] = frozenset()
    selected_skill: int | None = None
    scores: tuple[int | None, ...] = ()


def _find(ui, frame, label, region, *, threshold=.88):
    return ui.find(f"tavern_board_{label}", frame, region=region, threshold=threshold)


def _pixels(frame, box):
    x, y, width, height = box
    return frame[y:y + height, x:x + width]


def read_turn(ui, frame):
    if _find(ui, frame, "turn", (49, 68, 81, 38)) is None:
        return None
    if not ui.find_bright(
        "tavern_board_round_suffix", frame, region=(76, 96, 55, 46), threshold=.90,
    ):
        return None

    # Completed turns replace filled violet diamonds with black ones from the top down.
    markers = []
    for x, y in ROUND_MARKERS:
        blue, green, red = np.median(frame[y - 2:y + 3, x - 2:x + 3], axis=(0, 1))
        if blue < 28 and green < 28 and red < 28:
            markers.append(False)
        elif blue > 150 and blue > red + 45 and red > green + 20:
            markers.append(True)
        else:
            return None
    remaining = sum(markers)
    if remaining and markers == sorted(markers):
        turn = 6 - remaining
        if _round_digit(frame) == turn:
            return turn
    return None


def _round_digit(frame):
    mask = _pixels(frame, (49, 98, 32, 40)).min(axis=2) > 188
    y, x = np.nonzero(mask)
    if len(y) < 100 or not 29 <= y.max() - y.min() <= 34:
        return None
    glyph = mask[y.min():y.max() + 1, x.min():x.max() + 1]
    normalized = cv2.resize(glyph.astype(np.float32), (12, 16), interpolation=cv2.INTER_AREA)
    digits = _score_glyphs()
    distance, digit = min(
        (np.abs(normalized - digits[index]).mean(), index) for index in range(1, 6)
    )
    return digit if distance <= .23 else None


def _gold(ui, frame, label, region):
    box = _find(ui, frame, label, region, threshold=.92)
    return box if box and _gold_button(frame, box) else None


def _card_arrows(ui, frame):
    return tuple(
        ui.find_bright(
            "tavern_board_arrow", frame,
            region=(x - 32, 529, 64, 57), threshold=.76, light=202,
        )
        for x in CARD_CENTERS
    )


def _decide(ui, frame):
    back = ui.find_bright("tavern_board_back", frame, region=BACK_REGION, threshold=.92)
    return _gold(ui, frame, "decide", DECIDE_REGION) if back else None


def _next(ui, frame):
    return _gold(ui, frame, "next", NEXT_REGION)


def _phase(ui, frame):
    if _decide(ui, frame):
        active = [
            index for index, x in enumerate(SKILL_CARD_CENTERS)
            if _cyan(_pixels(frame, (x - 52, 551, 105, 40))).sum() >= 310
        ]
        return "skills", active[0] if len(active) == 1 else None
    arrows = _card_arrows(ui, frame)
    hidden = tuple(index for index, arrow in enumerate(arrows) if not arrow)
    if _next(ui, frame):
        if len(hidden) == 1:
            return "preview", hidden[0]
    elif not hidden:
        return "cards", None
    return None, None


def read_phase(ui, frame):
    return _phase(ui, frame)[0] if read_turn(ui, frame) is not None else None


def next_button(ui, frame):
    return _next(ui, frame) if read_phase(ui, frame) == "preview" else None


def decide_button(ui, frame):
    return _decide(ui, frame) if read_turn(ui, frame) is not None else None


@lru_cache(maxsize=1)
def _percent_glyphs():
    atlas = template("tavern_board_percent_digits")[:, :, 0].astype(np.float32) / 255
    return dict(zip("+%01582", np.hsplit(atlas, 7)))


def _glyph_distance(mask, glyph):
    chip = cv2.resize(mask.astype(np.float32), (12, 16), interpolation=cv2.INTER_AREA)
    reference = _percent_glyphs()[glyph]
    distance = float(np.abs(chip - reference).mean())
    # A raised outer card tilts the narrow stem of 1 by about two pixels.
    # Compare both inclinations without relaxing the threshold for 8 or 0.
    height, width = mask.shape
    if glyph == "1" and distance > .25 and width <= .60 * height:
        rows = np.arange(height)[:, None]
        shift = np.rint(np.linspace(-1, 1, height)).astype(int)[:, None]
        for direction in (-1, 1):
            upright = np.zeros((height, width + 2), dtype=np.uint8)
            upright[rows, np.arange(width) + 1 + direction * shift] = mask
            cropped = upright[:, upright.any(axis=0)]
            chip = cv2.resize(cropped.astype(np.float32), (12, 16), interpolation=cv2.INTER_AREA)
            distance = min(distance, float(np.abs(chip - reference).mean()))
    return distance


def _card_category(frame, x, y):
    # Each card has an unlettered area of its color immediately left of the plus.
    blue, green, red = np.median(frame[y + 2:y + 6, x - 11:x - 5], axis=(0, 1))
    if red > blue + 40 and blue > green + 22:
        return "food"
    if red > green + 27 and green > blue + 35:
        return "service"
    if min(blue, green) > red + 38 and abs(blue - green) < 22:
        return "drink"
    return None


def _read_card(frame, center, skill_phase):
    top, left = 552, center - 53
    sample = frame[top:650, left:center + 48].astype(np.int16)
    blue, green, red = np.moveaxis(sample, -1, 0)
    mask = (green >= 70) & (green - blue >= 34) & (green - red >= 42)
    _, labels, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8))
    glyphs = sorted(
        (x, y, width, height, index)
        for index, (x, y, width, height, area) in enumerate(stats[1:], 1)
        if area >= 50 and 7 <= width <= 26 and 10 <= height <= 28
    )
    if len(glyphs) not in (3, 4):
        return None
    span = glyphs[-1][0] + glyphs[-1][2] - glyphs[0][0]
    if not 43 <= span <= 78 or max(y for _, y, _, _, _ in glyphs) - min(
        y for _, y, _, _, _ in glyphs
    ) > 13:
        return None
    symbol_masks = [
        labels[y:y + height, x:x + width] == index for x, y, width, height, index in glyphs
    ]
    if _glyph_distance(symbol_masks[0], "+") > .21 or _glyph_distance(symbol_masks[-1], "%") > .30:
        return None

    values = ("5",) if len(glyphs) == 3 else ("10", "20", "80")
    matches = []
    for value in values:
        distances = tuple(_glyph_distance(symbol, digit) for symbol, digit in zip(symbol_masks[1:-1], value))
        # The slanted 1 on a raised preview card shifts farther from the upright atlas glyph.
        if all(distance <= (.25 if digit == "1" else .23) for distance, digit in zip(distances, value)):
            matches.append((max(distances), value))
    if not matches:
        return None
    _, number = min(matches)
    px, py = left + glyphs[0][0], top + glyphs[0][1]
    category = _card_category(frame, px, py)
    if category is None:
        return None
    box = (center - 24, 629 if skill_phase else 618, 48, 55)
    return Card(category, int(number), box, _card_floor(frame, center) if number in ("10", "20") else None)


def _card_floor(frame, center):
    # The printed floor is separate from the percentage and applies only to this card.
    chip = cv2.cvtColor(_pixels(frame, (center + 32, 621, 61, 78)), cv2.COLOR_BGR2GRAY)
    results = sorted(
        (max(cv2.matchTemplate(chip, variant, cv2.TM_CCOEFF_NORMED).max() for variant in variants), floor)
        for floor, variants in _floor_templates()
    )
    score, floor = results[-1]
    return floor if score >= .89 and score - results[-2][0] >= .015 else None


@lru_cache(maxsize=1)
def _floor_templates():
    floors = []
    for floor in range(1, 4):
        badge = cv2.cvtColor(template(f"tavern_board_floor{floor}"), cv2.COLOR_BGR2GRAY)
        height, width = badge.shape
        variants = []
        for angle in (-10, -5, 0, 5, 10):
            for scale in (.9, 1):
                transform = cv2.getRotationMatrix2D((width / 2, height / 2), angle, scale)
                variant = cv2.warpAffine(badge, transform, (width, height), borderMode=cv2.BORDER_REFLECT)
                variants.append(variant[4:-4, 4:-4])
        floors.append((floor, variants))
    return floors


def _read_cells(frame, preview_category=None, preview_targets=frozenset(), *, skill_targets=frozenset()):
    cells = []
    for index, (x, y) in enumerate(ROOMS):
        categories = set()
        for offset, category in zip((142, 202, 262), CATEGORIES):
            chip = _pixels(frame, (x + offset - 12, y + 24, 24, 20))
            # An affected room's preview can dim the corresponding buff icon.
            light = 130 if category == preview_category and index in preview_targets else 145
            if (chip.min(axis=2) >= light).mean() >= .18:
                categories.add(category)
            elif np.median(chip.max(axis=2)) >= 32:
                # On the staff screen a room outline tints even the unused slots.
                # Require a dark, saturated background without any bright icon.
                peak = chip.max(axis=2)
                tint = (peak <= 110) & (peak.astype(int) - chip.min(axis=2) >= 30)
                if index not in skill_targets or tint.mean() < .95:
                    return None
        cells.append(frozenset(categories))
    return tuple(cells)


def _outlined_rooms(frame, *, skill_phase=False):
    # The animated proposal can cover the left end of the top edge. Only
    # staff selection has these badges. Preview highlights may be much shorter.
    width = 248 if skill_phase else 84
    targets = set()
    for index, (x, y) in enumerate(ROOMS):
        blue, green, red = np.moveaxis(
            _pixels(frame, (x + 20, y - 2, width, 8)).astype(np.int16), -1, 0,
        )
        gold = (red > 118) & (green > 93) & (green > blue + 63)
        pink = (red > 135) & (red > blue + 35) & (blue > green + 25)
        green_outline = (green > 130) & (green > red + 42) & (green > blue + 20)
        edge = (gold | pink | green_outline).any(axis=0)
        if edge[:84].mean() >= .90 or (skill_phase and edge[84:].mean() >= .90):
            targets.add(index)
    return frozenset(targets)


def _cyan(chip):
    blue, green, red = np.moveaxis(chip.astype(np.int16), -1, 0)
    return (blue > 165) & (green > 155) & (green > red + 50) & (blue > red + 60)


def _proposal(frame, index):
    x, y = ROOMS[index]
    chip = _pixels(frame, (x + 9, y + 1, 70, 74))
    if _cyan(chip).sum() >= 1100:
        return "selected"
    blue, green, red = np.moveaxis(chip.astype(np.int16), -1, 0)
    # Exclude the pink top border, which also spans rooms with spent skills.
    pink = (red > 205) & (red > green + 110) & (blue > 32) & (blue < 164)
    pink = pink[10:]
    # During the flip the label narrows but still spans several dense rows.
    # A thin horizontal glow or a narrow vertical streak is not a proposal.
    if pink.sum() >= 200 and (pink.sum(axis=1) >= 12).sum() >= 7 and pink.any(axis=0).sum() >= 24:
        return "available"
    return None


def _skills(frame):
    available = set()
    selected = []
    for index in range(len(ROOMS)):
        status = _proposal(frame, index)
        if status == "selected":
            selected.append(index)
        elif status == "available":
            available.add(index)
    if len(selected) > 1:
        return frozenset(), None
    if selected:
        available.add(selected[0])
    return frozenset(available), selected[0] if selected else None


def skill_button(ui, frame, index):
    if not 0 <= index < len(ROOMS) or read_phase(ui, frame) != "skills" or not _proposal(frame, index):
        return None
    x, y = ROOMS[index]
    return x + 14, y + 29, 56, 47


@lru_cache(maxsize=1)
def _score_glyphs():
    atlas = template("tavern_board_score_digits")[:, :, 0].astype(np.float32) / 255
    return tuple(np.hsplit(atlas, 10))


def _score_number(chip):
    blue, green, red = np.moveaxis(chip.astype(np.int16), -1, 0)
    white = chip.min(axis=2) > 188
    lime = (green > 144) & (green > blue + 55) & (green > red + 75) & (blue > 44)
    digits = []
    # Scores are right-aligned at a fixed pitch. The sparkles can connect adjacent glyphs.
    for left in (90, 68, 46, 24, 2):
        region = slice(left, left + 22)
        mask = lime[:, region] if lime[:, region].sum() >= 110 else white[:, region]
        if mask.sum() < 96:
            break
        _, labels, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8))
        candidates = [
            index for index, (_, y, width, height, area) in enumerate(stats[1:], 1)
            if y <= 5 and 8 <= width <= 22 and 21 <= height <= 29 and area >= 135
        ]
        if len(candidates) != 1:
            return None
        index = candidates[0]
        x, y, width, height, _ = stats[index]
        symbol = (labels[y:y + height, x:x + width] == index).astype(np.float32)
        resized = cv2.resize(symbol, (12, 16), interpolation=cv2.INTER_AREA)
        distances = sorted(
            (np.abs(resized - expected).mean(), digit) for digit, expected in enumerate(_score_glyphs())
        )
        distance, digit = distances[0]
        if distance > .23 or distances[1][0] - distance < .028:
            return None
        digits.append(str(digit))
    return int("".join(reversed(digits))) if len(digits) >= 3 else None


def _read_scores(frame):
    return tuple(_score_number(_pixels(frame, (x + 178, y + 104, 112, 32))) for x, y in ROOMS)


def read_board(ui, frame):
    turn = read_turn(ui, frame)
    if turn is None:
        return None
    phase, selected = _phase(ui, frame)
    if phase is None:
        return None
    skill_phase = phase == "skills"
    centers = SKILL_CARD_CENTERS if skill_phase else CARD_CENTERS
    cards = tuple(_read_card(frame, center, skill_phase) for center in centers)
    preview_targets = frozenset()
    preview_category = None
    if selected is not None:
        card = cards[selected]
        if card is None:
            return None
        if phase == "preview":
            preview_category = card.category
            preview_targets = _outlined_rooms(frame)
    elif any(card is None for card in cards):
        return None

    # Preview glow can obscure projected buffs. Skill selection uses the board after Next.
    skill_targets = _outlined_rooms(frame, skill_phase=True) if skill_phase else frozenset()
    cells = _read_cells(frame, preview_category, preview_targets, skill_targets=skill_targets)
    if cells is None and phase != "preview":
        return None
    available, selected_skill = _skills(frame) if skill_phase else (frozenset(), None)
    return Board(
        turn, phase, cards, cells, selected, preview_targets, available, selected_skill, _read_scores(frame),
    )
