"""Recognize the foreground exploration bonus-quest announcement."""


BONUS_TITLE = (450, 104, 380, 77)
BONUS_BODY = (438, 493, 404, 61)
BONUS_NEXT = (544, 585, 192, 55)
# The lookup target is the modal; the tap lies below the list's cards and scrollbar.
BONUS_DISMISS_TAP = (638, 688, 4, 4)


def bonus_popup(ui, frame):
    return bool(
        ui.find_bright("exploration_bonus_body", frame, region=BONUS_BODY)
        and ui.find_bright("exploration_bonus_title", frame, region=BONUS_TITLE, threshold=.86, light=150)
        and ui.find_bright("common_claim_next", frame, region=BONUS_NEXT, threshold=.88, light=205)
    )
