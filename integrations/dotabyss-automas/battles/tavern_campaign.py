"""Recognize the two free bonus-operation dialogs, independently of paid replay."""

from functools import lru_cache

import cv2
import numpy as np

from .common import IMAGES


@lru_cache(maxsize=1)
def _labels():
    # Green-channel text samples from the 1280x720 client.
    with np.load(IMAGES / "tavern_campaign.npz") as data:
        return dict(data)


def _matches(frame, name, x, y, threshold=.90):
    label = _labels()[name]
    h, w = label.shape
    area = frame[y - 4:y + h + 4, x - 5:x + w + 5, 1]
    return cv2.matchTemplate(area, label, cv2.TM_CCOEFF_NORMED).max() >= threshold


def campaign_offer(ui, frame):
    return bool(
        ui.find_bright("tavern_scene_free_confirm_title", frame, region=(590, 190, 100, 55))
        and _matches(frame, "offer", 461, 316)
        and _matches(frame, "one_left", 516, 359)
        and _matches(frame, "skip", 584, 465)
        and np.mean(frame[462:491, 558:703].min(axis=2) > 190) > .50
    )


def campaign_confirmation(ui, frame):
    return bool(
        ui.find_bright("tavern_scene_free_confirm_title", frame, region=(590, 122, 100, 55))
        and _matches(frame, "campaign", 495, 334)
        and _matches(frame, "count", 660, 386, .94)  # 1 / 1
        and _matches(frame, "confirm", 696, 533)
        and np.mean(cv2.inRange(frame[533:563, 660:825], (0, 150, 220), (110, 255, 255)) > 0) > .50
    )
