"""Identify limited-time campaign cards and their separate exploration counter."""

import numpy as np

from .numbers import read_number


CAMPAIGN_ATTEMPTS = 6
BADGES = ("exploration_campaign_badge", "exploration_campaign_badge_glow")


def campaign_badges(ui, frame):
    """Return visible campaign marks from the rightmost card to the leftmost."""
    if not ui.find_bright("exploration_list", frame, region=(85, 10, 220, 50)):
        return ()
    matches = []
    width = frame.shape[1]
    for left in range(0, width, 240):
        # Adjacent search windows overlap by more than a full badge.
        region = (left, 322, min(400, width - left), 73)
        for name in BADGES:
            badge = ui.find(name, frame, region=region, threshold=.88)
            if not badge:
                continue
            x, y, w, h = badge
            if any(abs(x - match[0]) < 20 for match in matches):
                continue
            _, green, red = np.moveaxis(frame[y:y + h, x:x + w], -1, 0)
            if np.mean((red >= 150) & (red.astype(np.int16) - green >= 105)) >= .50:
                matches.append(badge)
    return tuple(sorted(matches, reverse=True))


def campaign_cards(ui, frame):
    """Pair Start and its own counter label beneath each visible campaign mark."""
    cards = []
    for x, _, w, _ in campaign_badges(ui, frame):
        # A neighboring card is about 360 pixels away. These crops stay below this mark.
        center = x + w // 2
        start = ui.find("exploration_start", frame, region=(center - 46, 516, 92, 48), threshold=.86)
        label = ui.find("exploration_attempt_label", frame,
                        region=(max(0, center - 70), 549, 95, 32), threshold=.86)
        cards.append((start, label))
    return tuple(cards)


def campaign_attempts(ui, frame, label):
    """Read a counter with the campaign's independently verified /6 limit."""
    x, y, width, height = label
    right = x + width
    if not ui.find("exploration_campaign_limit", frame,
                   region=(right + 24, y, 13, height), threshold=.90):
        return None
    # The native small 6 can be missed by the generic glyph reader. The same
    # raster appears on both sides of the slash, at independently bounded positions.
    if ui.find("exploration_campaign_limit", frame,
               region=(right + 7, y, 15, height), threshold=.94):
        return CAMPAIGN_ATTEMPTS, CAMPAIGN_ATTEMPTS
    remaining = read_number(frame, (right + 8, y + 1, 12, height - 1), min_height=8, max_difference=.26)
    if remaining is not None and remaining > CAMPAIGN_ATTEMPTS:
        remaining = None
    return remaining, CAMPAIGN_ATTEMPTS
