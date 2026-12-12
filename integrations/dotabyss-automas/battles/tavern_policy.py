"""Choose tavern cards and staff from the observed board."""

from collections.abc import Collection, Sequence
from typing import Protocol


FOOD = "food"
DRINK = "drink"
SERVICE = "service"
BUFFS = frozenset((FOOD, DRINK, SERVICE))
STAFF = tuple(range(9))
CARD_PRIORITY = {5: 2, 10: 1, 80: 0}
FULL_BUFF_CARD_PRIORITY = {80: 2, 5: 1, 10: 0}
CARD_TARGET_COUNTS = {5: 9, 10: 3, 80: 1}
MAX_RESTARTS = 3

# These positions and effects come from the actual staff proposal panels.
SPREADS = {3: (SERVICE, DRINK), 4: (DRINK, SERVICE), 5: (FOOD, DRINK), 7: (DRINK, FOOD)}
ROUND_TWO_STAFF = (1, 3, 4, 5)
BOTTOM_ROW = (6, 7, 8)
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
        complete = turn >= 3 and all_buffed(projected)
        priority = CARD_PRIORITY[card.percent] if turn <= 3 else 0
        if complete:
            priority = FULL_BUFF_CARD_PRIORITY[card.percent]
        opening = FIRST_TURN_BUFF_PRIORITY[card.category] if turn == 1 else 0
        rank = (complete, priority, *_coverage(projected), opening, card.percent * score, -index)
        options.append((rank, index))
    return max(options)[1] if options else None


def possible_full_buff_cards(turn, cards, cells):
    # A +80% card can fill one missing buff, but its recipient only appears in the preview.
    missing = [buff for cell in cells for buff in BUFFS - cell]
    if turn < 3 or len(missing) != 1:
        return ()
    return tuple(index for index, card in enumerate(cards)
                 if card and card.percent == 80 and card.category == missing[0] and card.targets is None)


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
    weights = _weights(scores)
    bonuses = {6: 20 * sum(weights), 7: 0,
               8: 30 * sum(weight for weight, cell in zip(weights, cells) if FOOD in cell)}
    choices = [index for index in BOTTOM_ROW if index in available]
    if choices:
        return max(choices, key=lambda index: bonuses[index])
    # Staff can propose only once. The other score skills are in the first row.
    top_row = (0, 2, 1) if all_buffed(cells) else (1, 0, 2)
    return next((index for index in top_row if index in available), None)


def choose_skill(turn: int, card_percent: int, cells, available: Collection[int], *, scores=None):
    """Choose a verified available staff position from the board after the card."""
    if len(cells) != len(STAFF) or card_percent not in CARD_PRIORITY:
        return None
    if turn == 1:
        return 6 if 6 in available else None
    if turn == 2:
        if card_percent != 5:
            return 8 if 8 in available else None
        choices = [index for index in ROUND_TWO_STAFF if index in available]
        spread = _best_spread(cells, choices)
        return spread if spread is not None else next(iter(choices), None)
    if turn == 3 and not all_buffed(cells):
        spread = _best_spread(cells, available)
        if spread is not None:
            return spread
    if 3 <= turn <= 5:
        return _score_skill(cells, available, scores)
    return None
