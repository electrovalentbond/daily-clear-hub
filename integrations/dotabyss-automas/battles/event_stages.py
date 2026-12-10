"""Screen anchors for the Hard stages of generic Story Events."""

import cv2
import numpy as np

from .claims import _gold_button
from .common import BACK_BUTTON, template


STORY_STAMINA = (588, 21, 115, 24)
STORY_COST_ICON = "event_story_row_stamina"
STORY_COSTS = (1127, 189, 93, 494)
STORY_TITLE = (96, 13, 251, 46)
STORY_STAGE_TAB = (871, 76, 182, 43)
NORMAL_TAB = (805, 140, 111, 35)
HARD_TAB = (1035, 140, 92, 35)


def story_event(ui, frame):
    if not ui.find_bright("common_back", frame, region=BACK_BUTTON):
        return False
    x, y, width, height = STORY_TITLE
    # Match the white category caption independently of the featured event artwork.
    region = (frame[y:y + height, x:x + width].min(axis=2) >= 205).astype(np.uint8)
    anchor = (template("event_story_title").min(axis=2) >= 205).astype(np.uint8)
    return bool(cv2.matchTemplate(region, anchor, cv2.TM_CCOEFF_NORMED).max() >= .90)


def _difficulty_tab(frame, name, region):
    x, y, width, height = region
    pixels = frame[y:y + height, x:x + width, 1]
    anchor = template(name)[:, :, 1]
    # Both selected white and idle lavender labels are lighter than their fill in the green channel.
    scores = cv2.matchTemplate(pixels, anchor, cv2.TM_CCOEFF_NORMED)
    _, score, _, (left, top) = cv2.minMaxLoc(scores)
    if score < .92:
        return None
    height, width = anchor.shape
    x, y = x + left, y + top
    blue, green, red = np.median(frame[y:y + height, x:x + width], axis=(0, 1))
    box = x, y, width, height
    if 170 <= blue <= 225 and 77 <= green <= 125 and 88 <= red <= 141:
        return box, True
    if 35 <= blue <= 86 and 27 <= green <= 67 and 28 <= red <= 75:
        return box, False
    return None


def story_hard_tab(ui, frame):
    """Return the verified Hard control and its selection state."""
    if not (story_event(ui, frame) and ui.find_bright("event_stage_tab_active", frame, region=STORY_STAGE_TAB)):
        return None
    normal = _difficulty_tab(frame, "event_story_tab_normal", NORMAL_TAB)
    hard = _difficulty_tab(frame, "event_story_tab_hard", HARD_TAB)
    return hard if normal and hard and normal[1] != hard[1] else None


def _hard_row_badge(ui, frame, stamina_icon):
    _, y, _, _ = stamina_icon
    return ui.find("event_story_row_hard", frame, region=(688, y - 45, 123, 36))


def story_hard_evidence(ui, frame):
    """Confirm Hard stages are visible even if every stage is currently locked."""
    tab = story_hard_tab(ui, frame)
    if tab and tab[1]:
        icon = ui.find(STORY_COST_ICON, frame, region=STORY_COSTS)
        return bool(icon and _hard_row_badge(ui, frame, icon))
    return False


def story_hard_row(ui, frame, stamina_icon):
    """Return clear status and the challenge tap for a verified enabled Hard row."""
    tab = story_hard_tab(ui, frame)
    if not (tab and tab[1] and _hard_row_badge(ui, frame, stamina_icon)):
        return None
    x, y, _, _ = stamina_icon
    if not _gold_button(frame, (x - 10, y - 27, 80, 25)):
        return None
    challenge = ui.find("event_story_row_challenge", frame, region=(x + 4, y - 28, 66, 33), threshold=.87)
    if challenge is None:
        return None
    clear = ui.find("event_story_row_clear", frame, region=(658, y - 77, 115, 43))
    x, y, width, height = challenge
    return bool(clear), x + width // 2, y + height // 2
