"""Claim the Japanese client's gift box and mission rewards from verified screens."""

from time import monotonic, sleep

import cv2
import numpy as np

from .common import BACK_BUTTON, CLAIM_NEXT, BattleError, template


GIFT_ENTRY = (1171, 516, 76, 62)
GIFT_BADGE = (1155, 498, 57, 37)
GIFT_CLOSE = (438, 594, 193, 107)
GIFT_BULK = (635, 594, 219, 107)
GIFT_CORNER = (1198, 12, 72, 54)
GIFT_COUNTER = (1094, 551, 131, 57)
MISSION_ENTRY = (1170, 406, 82, 83)
MISSION_DAILY = (625, 73, 147, 66)
MISSION_LIMITED = (921, 73, 158, 66)
MISSION_BULK = (991, 516, 263, 107)
RECEIPT_TITLE = (473, 30, 329, 153)
RECEIPT_BODY = (389, 86, 505, 195)
RECEIPT_OK = (544, 500, 195, 198)


def _pixels(frame, box):
    x, y, width, height = box
    return frame[y:y + height, x:x + width]


def _gold_button(frame, box):
    blue, green, red = cv2.split(_pixels(frame, box))
    return float(np.mean((red >= 225) & (green >= 153) & (blue < 88))) >= .35


def _visible_close(frame, box):
    return float(np.mean(_pixels(frame, box).min(axis=2) >= 200)) >= .35


def _bulk_state(frame, box):
    if box is None:
        return "disabled"
    if _gold_button(frame, box):
        return "active"
    channels = np.median(_pixels(frame, box), axis=(0, 1))
    if channels.max() - channels.min() <= 28:
        return "disabled"
    return None


def _find_bulk(frame, region):
    # Match the same lettering on the yellow and gray variants, then check the fill color.
    image = cv2.cvtColor(_pixels(frame, region), cv2.COLOR_BGR2GRAY)
    anchor = cv2.cvtColor(template("claims_bulk"), cv2.COLOR_BGR2GRAY)
    height, width = anchor.shape
    if image.shape[0] < height or image.shape[1] < width:
        return None
    negative, positive, reversed_at, normal_at = cv2.minMaxLoc(
        cv2.matchTemplate(image, anchor, cv2.TM_CCOEFF_NORMED)
    )
    inverted = -negative > positive
    if max(positive, -negative) < .88:
        return None
    x, y = reversed_at if inverted else normal_at
    box = x + region[0], y + region[1], width, height
    state = _bulk_state(frame, box)
    return box if state and (not inverted or state == "disabled") else None


def _gift_has_number(frame):
    badge = _pixels(frame, GIFT_BADGE)
    blue, green, red = cv2.split(badge)
    pink = ((red >= 220) & (green <= 70) & (blue <= 120)).astype(np.uint8)
    _, _, stats, _ = cv2.connectedComponentsWithStats(pink, connectivity=8)
    for x, y, width, height, area in stats[1:]:
        if width >= 22 and 14 <= height <= 23 and area >= 150:
            digit = badge[y + 4:y + height - 3, x + width // 4:x + 3 * width // 4]
            if np.count_nonzero(digit.min(axis=2) >= 200) >= 8:
                return True
    return False


def _gift_empty(frame):
    # In the fixed N/300 counter, a zero matches both trailing zeros.
    text = (_pixels(frame, GIFT_COUNTER).min(axis=2) > 175).astype(np.uint8)
    _, _, stats, _ = cv2.connectedComponentsWithStats(text, connectivity=8)
    glyphs = sorted((x, y, w, h) for x, y, w, h, area in stats[1:]
                    if 12 <= h <= 23 and 4 <= w <= 22 and area >= 25)
    if len(glyphs) != 5 or glyphs[1][2] > 11:
        return False
    if max(y for _, y, _, _ in glyphs) - min(y for _, y, _, _ in glyphs) > 2:
        return False
    masks = [cv2.resize(text[y:y + h, x:x + w], (16, 20), interpolation=cv2.INTER_NEAREST)
             for x, y, w, h in glyphs]
    return max(np.mean(masks[0] != masks[3]), np.mean(masks[0] != masks[4])) < .14


def _gift_controls(ui, frame):
    close = ui.find("claims_close", frame, region=GIFT_CLOSE, threshold=.87)
    if not close or not _visible_close(frame, close):
        return None
    if not ui.find("exploration_detail_close", frame, region=GIFT_CORNER):
        return None
    if _gift_empty(frame):
        return close, None
    bulk = _find_bulk(frame, GIFT_BULK)
    if bulk:
        return close, bulk
    return None


def _mission_controls(ui, frame):
    back = ui.find("common_back", frame, region=BACK_BUTTON)
    daily = ui.find("claims_daily", frame, region=MISSION_DAILY, threshold=.84)
    limited = ui.find("claims_limited", frame, region=MISSION_LIMITED, threshold=.84)
    if not back or not daily or not limited or not _visible_close(frame, back):
        return None
    bulk = _find_bulk(frame, MISSION_BULK)
    if bulk:
        return back, bulk
    return None


def _receipt_ok(ui, frame):
    if not (ui.find("claims_receipt_title", frame, region=RECEIPT_TITLE, threshold=.86)
            or ui.find("claims_receipt_body", frame, region=RECEIPT_BODY, threshold=.86)):
        return None
    ok = ui.find("claims_ok", frame, region=RECEIPT_OK)
    return ok if ok and _gold_button(frame, ok) else None


def _receipt_action(ui, frame):
    return _receipt_ok(ui, frame) or ui.find("common_claim_next", frame, region=CLAIM_NEXT, threshold=.85)


def _open_from_home(ui, controls, template, region, description):
    def entry(frame):
        if ui.home_visible(frame):
            return ui.find(template, frame, region=region)
        return None

    return ui.navigate(entry, lambda frame: controls(ui, frame), description=description)


def _claim_result(ui, controls, description):
    deadline = monotonic() + 12
    disabled_since = None
    while monotonic() < deadline:
        frame = ui.capture()
        if ui.close_overlays(frame):
            disabled_since = None
            continue
        if _receipt_action(ui, frame):
            return ui.navigate(
                lambda current: _receipt_action(ui, current),
                lambda current: controls(ui, current),
                description=f"{description}结算后的列表",
            )
        panel = controls(ui, frame)
        if panel and _bulk_state(frame, panel[1]) == "disabled":
            now = monotonic()
            if disabled_since is None:
                disabled_since = now
            elif now - disabled_since >= 1.25:
                return frame
        else:
            disabled_since = None
        sleep(.25)
    raise BattleError(f"点击{description}后未确认领取结果")


def _claim_all(ui, frame, controls, *, max_claims, description):
    for claims in range(max_claims + 1):
        panel = controls(ui, frame)
        if panel is None:
            raise BattleError(f"未能识别{description}按钮")
        _, bulk = panel
        if _bulk_state(frame, bulk) == "disabled":
            frame, bulk = _check_disabled(ui, controls, description)
            if _bulk_state(frame, bulk) == "disabled":
                return "done" if claims else "skipped"
        if claims == max_claims:
            break
        ui.click_box(bulk)
        frame = _claim_result(ui, controls, description)
    raise BattleError(f"未能确认{description}已全部领完")


def _check_disabled(ui, controls, description):
    # The client briefly disables the control while it loads more rewards.
    for _ in range(5):
        sleep(.25)
        frame = ui.capture()
        panel = controls(ui, frame)
        if panel is None:
            raise BattleError(f"等待{description}列表稳定时画面已变化")
        _, bulk = panel
        if _bulk_state(frame, bulk) == "active":
            break
    return frame, bulk


def claim_gifts(ui):
    ui.home()
    frame = ui.capture()
    if not ui.find("claims_gift_entry", frame, region=GIFT_ENTRY):
        raise BattleError("主城未找到礼物盒入口", status="wrong_scene")
    if not _gift_has_number(frame):
        return "skipped"

    frame = _open_from_home(ui, _gift_controls, "claims_gift_entry", GIFT_ENTRY, "礼物盒")
    # プレゼントボックス shows a 300-item capacity and a 100-item bulk limit.
    status = _claim_all(ui, frame, _gift_controls, max_claims=3, description="礼物一括领取")

    def close(frame):
        panel = _gift_controls(ui, frame)
        return panel[0] if panel else None

    frame = ui.navigate(close, ui.home_visible, description="礼物盒关闭后的主城")
    if _gift_has_number(frame):
        raise BattleError("关闭礼物盒后仍显示未领取礼物")
    return status


def claim_missions(ui):
    ui.home()
    frame = _open_from_home(ui, _mission_controls, "claims_mission_entry", MISSION_ENTRY, "任务奖励页")
    return _claim_all(ui, frame, _mission_controls, max_claims=16, description="任务奖励一括领取")
