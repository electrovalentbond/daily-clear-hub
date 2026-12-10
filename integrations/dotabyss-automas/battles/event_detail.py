"""Match the story event's stamina and skip controls at their native positions."""

from .claims import _gold_button


STORY_DETAIL_STAMINA = (854, 557, 64, 57)
STORY_DETAIL_BALANCES = ((982, 565, 90, 38), (1146, 567, 67, 33))


def story_detail_balance_regions(ui, frame):
    """Return the balance fields after locating the detail's stamina icon."""
    if ui.find("event_detail_stamina", frame, region=STORY_DETAIL_STAMINA):
        return STORY_DETAIL_BALANCES
    return None


def story_skip_confirm(ui, frame, region):
    """Find the available yellow confirmation in a verified stamina-skip dialog."""
    box = ui.find("exploration_confirm_skip", frame, region=region)
    return box if box and _gold_button(frame, box) else None
