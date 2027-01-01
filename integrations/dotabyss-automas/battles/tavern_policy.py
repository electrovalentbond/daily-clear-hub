"""Choose tavern cards and staff from the observed board."""

from collections.abc import Collection, Sequence
from typing import Protocol


FOOD = "food"
DRINK = "drink"
SERVICE = "service"
BUFFS = frozenset((FOOD, DRINK, SERVICE))
STAFF = tuple(range(9))
(
    LEFT_TOP, CENTER_TOP, RIGHT_TOP,
    LEFT_MIDDLE, CENTER_MIDDLE, RIGHT_MIDDLE,
    LEFT_BOTTOM, CENTER_BOTTOM, RIGHT_BOTTOM,
) = STAFF
CARD_PRIORITY = {5: 2, 10: 1, 20: 1, 80: 0}
FULL_BUFF_CARD_PRIORITY = {80: 2, 5: 1, 10: 0, 20: 0}
CARD_TARGET_COUNTS = {5: 9, 10: 3, 20: 3, 80: 1}
MAX_RESTARTS = 3

# These positions and effects come from the actual staff proposal panels.
SPREADS = {
    LEFT_MIDDLE: (SERVICE, DRINK),
    CENTER_MIDDLE: (DRINK, SERVICE),
    RIGHT_MIDDLE: (FOOD, DRINK),
    CENTER_BOTTOM: (DRINK, FOOD),
}
TOP_SCORE_ORDER = (RIGHT_TOP, CENTER_TOP, LEFT_TOP)
LOWER_SCORE_SKILLS = (LEFT_BOTTOM, RIGHT_BOTTOM)
FIRST_TURN_BUFF_PRIORITY = {SERVICE: 2, DRINK: 1, FOOD: 0}


class CardOffer(Protocol):
    percent: int
    category: str


def all_buffed(cells):
    return len(cells) == len(STAFF) and all(BUFFS <= cell for cell in cells)


def should_restart(turn, cells, restarts):
    return (turn == 4 and len(cells) == len(STAFF) and not all_buffed(cells)
            and 0 <= restarts < MAX_RESTARTS)


def _coverage(cells):
    return sum(BUFFS <= cell for cell in cells), sum(len(cell & BUFFS) for cell in cells)


def _grant(cells, buff, targets):
    return tuple(cell | {buff} if index in targets else cell for index, cell in enumerate(cells))


def _weights(scores):
    if (scores is not None and len(scores) == len(STAFF)
            and all(score is not None and score > 0 for score in scores)):
        return scores
    return (1,) * len(STAFF)


def choose_card(turn: int, cards: Sequence[CardOffer | None], cells, *, scores=None):
    """Return the index of the best verified offer in display order."""
    if not (1 <= turn <= 5 and len(cells) == len(STAFF)):
        return None
    priority = FULL_BUFF_CARD_PRIORITY if turn >= 3 and all_buffed(cells) else CARD_PRIORITY
    weights = _weights(scores)
    options = []
    for index, card in enumerate(cards):
        if card is None or card.percent not in CARD_PRIORITY or card.category not in BUFFS:
            continue
        targets = STAFF if card.percent == 5 else getattr(card, "targets", None)
        if targets is None:
            projected = cells
            # A single-target card's exact recipient may appear only in its preview.
            score = CARD_TARGET_COUNTS[card.percent] * min(weights)
        elif not targets or not all(0 <= target < len(STAFF) for target in targets):
            continue
        else:
            projected = _grant(cells, card.category, targets)
            score = sum(weights[target] for target in targets)
        opening = FIRST_TURN_BUFF_PRIORITY[card.category] if turn == 1 else 0
        rank = (priority[card.percent], *_coverage(projected), opening, card.percent * score, -index)
        options.append((rank, index))
    return max(options)[1] if options else None


def _best_spread(cells, available):
    current = _coverage(cells)
    options = []
    for index, (required, granted) in SPREADS.items():
        if index not in available:
            continue
        targets = {target for target, cell in enumerate(cells) if required in cell}
        progress = _coverage(_grant(cells, granted, targets))
        if progress > current:
            options.append((progress, -index))
    return -max(options)[1] if options else None


def _score_skill(cells, available, scores):
    for position in TOP_SCORE_ORDER:
        if position in available:
            return position

    weights = _weights(scores)
    bonuses = {
        LEFT_BOTTOM: 20 * sum(weights),
        RIGHT_BOTTOM: 30 * sum(weight for weight, cell in zip(weights, cells) if FOOD in cell),
    }
    choices = (position for position in LOWER_SCORE_SKILLS if position in available)
    return max(choices, key=bonuses.__getitem__, default=None)


def choose_skill(turn: int, card_percent: int, cells, available: Collection[int], *, scores=None):
    """Choose a verified available staff position from the board after the card."""
    if not (1 <= turn <= 5 and len(cells) == len(STAFF) and card_percent in CARD_PRIORITY):
        return None
    if turn == 1:
        return LEFT_BOTTOM if LEFT_BOTTOM in available else None
    if turn == 2 and card_percent != 5:
        return RIGHT_BOTTOM if RIGHT_BOTTOM in available else None
    if not all_buffed(cells):
        spread = _best_spread(cells, available)
        if spread is not None:
            return spread
    return _score_skill(cells, available, scores)
