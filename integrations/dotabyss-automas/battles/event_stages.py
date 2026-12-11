"""Screen anchors for the Hard stages of generic Story Events."""

import cv2
import numpy as np

from .claims import _gold_button
from .common import BACK_BUTTON, template


STORY_STAMINA = (588, 21, 115, 24)
STORY_COST_ICON = "event_story_row_stamina"
STORY_COSTS = (1127, 189, 93, 494)
STORY_TITLE = (96, 13, 251, 46)
STORY_STAGE_TAB = (860, 70, 205, 52)
HARD_TAB = (1035, 140, 92, 35)
NORMAL_FILL = (806, 150, 15, 13)
HARD_FILL = (1037, 150, 15, 13)


def story_event(ui, frame):
    if not ui.find_bright("common_back", frame, region=BACK_BUTTON):
        return False
    x, y, width, height = STORY_TITLE
    # Match the white category caption independently of the featured event artwork.
    region = (frame[y:y + height, x:x + width].min(axis=2) >= 205).astype(np.uint8)
    anchor = (template("event_story_title").min(axis=2) >= 205).astype(np.uint8)
    return bool(cv2.matchTemplate(region, anchor, cv2.TM_CCOEFF_NORMED).max() >= .90)


def _tab_label(frame, name, region, *, threshold=.88):
    x, y, width, height = region
    pixels = frame[y:y + height, x:x + width, 1]
    anchor = template(name)[:, :, 1]
    # Unselected labels are tinted. The green channel keeps their contrast against the fill.
    _, score, _, (left, top) = cv2.minMaxLoc(cv2.matchTemplate(pixels, anchor, cv2.TM_CCOEFF_NORMED))
    if score >= threshold:
        return x + left, y + top, anchor.shape[1], anchor.shape[0]
    return None


def story_stage_tab(ui, frame):
    """Read the Event Stages tab and whether it is selected."""
    if not story_event(ui, frame):
        return None
    name = "event_stage_tab_active"
    active = ui.find_bright(name, frame, region=STORY_STAGE_TAB, threshold=.88)
    if active:
        return active, True
    idle = _tab_label(frame, "event_stage_tab_idle", STORY_STAGE_TAB)
    if idle:
        x, y, width, height = idle
        pixels = frame[y:y + height, x:x + width]
        blue, green, red = np.median(pixels, axis=(0, 1))
        if blue >= 160 and green >= 105 and red <= 88:
            if np.quantile(pixels.min(axis=2), .90) >= 175:
                return idle, True
        elif 65 <= blue <= 139 and 54 <= green <= 105 and 36 <= red <= 91:
            return idle, False
    return None


def _difficulty_selected(frame, box):
    x, y, width, height = box
    blue, green, red = np.median(frame[y:y + height, x:x + width], axis=(0, 1))
    if 147 <= blue <= 233 and 70 <= green <= 139 and 83 <= red <= 150 and blue - red >= 45:
        return True
    if 30 <= blue <= 101 and 22 <= green <= 78 and 24 <= red <= 86 and blue - red <= 40:
        return False
    return None


def story_hard_tab(ui, frame):
    """Return the verified Hard control and its selection state."""
    stage_tab = story_stage_tab(ui, frame)
    if not (stage_tab and stage_tab[1]):
        return None
    hard = _tab_label(frame, "event_story_tab_hard", HARD_TAB)
    normal_selected = _difficulty_selected(frame, NORMAL_FILL)
    hard_selected = _difficulty_selected(frame, HARD_FILL)
    if hard and normal_selected is not None and hard_selected is not None and normal_selected != hard_selected:
        return hard, hard_selected
    return None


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
