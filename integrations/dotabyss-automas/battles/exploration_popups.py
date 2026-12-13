"""Recognize exploration announcements and event details."""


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


def event_detail_close(ui, frame):
    # 探索クエスト is also the prefix of 探索クエストイベント詳細.
    # The longer heading uses tighter spacing than the list page.
    if not ui.find_bright("exploration_list", frame, region=(475, 47, 180, 45), threshold=.78):
        return None
    close = ui.find("exploration_detail_close", frame, region=(1080, 40, 60, 60), threshold=.88)
    if close:
        x, y, w, h = close
        # Template correlation alone also matches the dimmed X behind a system message.
        pixels = frame[y:y + h, x:x + w]
        if ((pixels[:, :, 0] > 185) & (pixels[:, :, 1] > 185)).mean() > .15:
            return close
    return None
