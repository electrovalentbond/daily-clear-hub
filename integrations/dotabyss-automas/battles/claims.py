"""Claim the Japanese client's gift box and mission rewards from verified screens."""

from time import monotonic, sleep

import cv2
import numpy as np

from .common import BACK_BUTTON, CLAIM_NEXT, BattleError, template


GIFT_ENTRY = (1171, 516, 76, 62)
GIFT_BADGE = (1155, 498, 57, 37)
GIFT_CLOSE = (438, 594, 193, 107)
GIFT_BULK = (635, 594, 219, 107)
GIFT_TITLE = (484, 12, 310, 65)
GIFT_COUNTER = (1094, 551, 131, 57)
GIFT_TABS = (
    ("claims_gift_expiring", (65, 76, 155, 60), "期限あり"),
    ("claims_gift_permanent", (235, 76, 166, 60), "期限なし"),
)
GIFT_PROGRESS = ((44, 89, 544, 46), GIFT_COUNTER)
MISSION_ENTRY = (1170, 406, 82, 83)
MISSION_TITLE = (89, 8, 180, 58)
MISSION_BULK = (991, 516, 263, 107)
MISSION_PROGRESS = ((610, 77, 617, 449),)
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


def _bulk_controls(ui, frame, region, close):
    active = ui.find("claims_bulk", frame, region=region, threshold=.88)
    if active and _gold_button(frame, active):
        return close, active
    disabled = ui.find("claims_bulk_disabled", frame, region=region, threshold=.88)
    if disabled:
        blue, green, red = np.median(_pixels(frame, disabled), axis=(0, 1))
        if 140 <= blue <= 177 and 130 <= green <= 167 and 120 <= red <= 157:
            return close, None
    return None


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


def _gift_modal(ui, frame):
    close = ui.find("claims_close", frame, region=GIFT_CLOSE, threshold=.87)
    if not close or not _visible_close(frame, close):
        return None
    return close if ui.find("claims_gift_title", frame, region=GIFT_TITLE) else None


def _gift_empty(ui, frame):
    zero = ui.find("claims_gift_zero_count", frame, region=GIFT_COUNTER, threshold=.96)
    if not zero:
        return False
    x, y, _, height = zero
    prefix = frame[y:y + height, GIFT_COUNTER[0]:x]
    # The counter is right-aligned. Require no leading digit before 0/300.
    return np.count_nonzero(prefix.min(axis=2) >= 190) < 8


def _gift_controls(ui, frame):
    close = _gift_modal(ui, frame)
    if not close:
        return None
    panel = _bulk_controls(ui, frame, GIFT_BULK, close)
    if panel is not None:
        return panel
    return (close, None) if _gift_empty(ui, frame) else None


def _gift_tab(frame, name, region):
    image = cv2.cvtColor(_pixels(frame, region), cv2.COLOR_BGR2GRAY)
    label = cv2.cvtColor(template(name), cv2.COLOR_BGR2GRAY)
    _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(image, label, cv2.TM_CCOEFF_NORMED))
    if score < .88:
        return None, False
    box = (x + region[0], y + region[1], label.shape[1], label.shape[0])
    blue, green, red = np.median(_pixels(frame, box), axis=(0, 1))
    return box, bool(blue >= 150 and green >= 100 and red <= 105)


def _open_gift_tab(ui, name, region, description):
    def button(frame):
        if _gift_modal(ui, frame):
            box, selected = _gift_tab(frame, name, region)
            if not selected:
                return box
        return None

    def arrived(frame):
        return _gift_controls(ui, frame) and _gift_tab(frame, name, region)[1]

    return ui.navigate(button, arrived, description=f"礼物盒 {description}")


def _mission_controls(ui, frame):
    back = ui.find("common_back", frame, region=BACK_BUTTON)
    if not back or not _visible_close(frame, back):
        return None
    # The white title overlays the city, whose artwork can change with the map position.
    header = (_pixels(frame, MISSION_TITLE).min(axis=2) > 175).astype(np.uint8)
    title = (template("claims_mission_title").min(axis=2) > 175).astype(np.uint8)
    if cv2.matchTemplate(header, title, cv2.TM_CCOEFF_NORMED).max() < .86:
        return None
    return _bulk_controls(ui, frame, MISSION_BULK, back)


def _receipt_ok(ui, frame):
    if not (ui.find("claims_receipt_title", frame, region=RECEIPT_TITLE, threshold=.86)
            or ui.find("claims_receipt_body", frame, region=RECEIPT_BODY, threshold=.86)
            or ui.find("claims_gift_receipt_body", frame, region=RECEIPT_BODY, threshold=.86)):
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


def _claim_result(ui, controls, description, proof):
    started = monotonic()
    disabled_since = None
    unchanged = True
    retried = False
    while monotonic() < started + 12:
        frame = ui.capture()
        if ui.close_overlays(frame):
            disabled_since = None
            unchanged = False
            continue
        if _receipt_action(ui, frame):
            return ui.navigate(
                lambda current: _receipt_action(ui, current),
                lambda current: controls(ui, current),
                description=f"{description}结算后的列表",
            )
        panel = controls(ui, frame)
        unchanged = (unchanged and panel is not None and panel[1] is not None
                     and all(np.array_equal(_pixels(frame, region), before) for region, before in proof))
        if panel and panel[1] is None:
            now = monotonic()
            if disabled_since is None:
                disabled_since = now
            elif now - disabled_since >= 1.25:
                return frame
        else:
            disabled_since = None
        if unchanged and not retried and monotonic() - started >= 4:
            # Reissue only if the same enabled claim and undisputed pre-click data persisted.
            ui.submit(panel[1])
            retried = True
        sleep(.25)
    raise BattleError(f"点击{description}后未确认领取结果")


def _claim_all(ui, frame, controls, *, max_claims, description, proof_regions):
    for claims in range(max_claims + 1):
        panel = controls(ui, frame)
        if panel is None:
            raise BattleError(f"未能识别{description}按钮")
        _, bulk = panel
        if bulk is None:
            frame, bulk = _check_disabled(ui, controls, description)
            if bulk is None:
                return "done" if claims else "skipped"
        if claims == max_claims:
            break
        proof = [(region, _pixels(frame, region).copy()) for region in proof_regions]
        ui.submit(bulk)
        frame = _claim_result(ui, controls, description, proof)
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
        if bulk is not None:
            break
    return frame, bulk


def claim_gifts(ui):
    frame = ui.capture()
    status = "skipped"
    if ui.find("claims_gift_receipt_body", frame, region=RECEIPT_BODY, threshold=.86):
        frame = ui.navigate(lambda current: _receipt_ok(ui, current),
                            lambda current: _gift_modal(ui, current), description="礼物收据后的礼物盒")
        status = "done"
    elif not _gift_modal(ui, frame):
        ui.home()
        frame = ui.capture()
        if not ui.find("claims_gift_entry", frame, region=GIFT_ENTRY):
            raise BattleError("主城未找到礼物盒入口", status="wrong_scene")
        if not _gift_has_number(frame):
            return status
        frame = _open_from_home(ui, _gift_modal, "claims_gift_entry", GIFT_ENTRY, "礼物盒")

    for name, region, label in GIFT_TABS:
        if _gift_empty(ui, frame):
            break
        frame = _open_gift_tab(ui, name, region, label)
        # The box holds up to 300 gifts and a bulk action takes at most 100.
        result = _claim_all(ui, frame, _gift_controls, max_claims=3,
                            description="礼物一括领取", proof_regions=GIFT_PROGRESS)
        if result == "done":
            status = result
        frame = ui.capture()

    empty = _gift_modal(ui, frame) and _gift_empty(ui, frame)
    frame = ui.navigate(lambda current: _gift_modal(ui, current), ui.home_visible,
                        description="礼物盒关闭后的主城")
    if not empty and _gift_has_number(frame):
        raise BattleError("礼物盒两个分类检查后仍有未领取礼物")
    return status


def claim_missions(ui):
    frame = ui.capture()
    if not _mission_controls(ui, frame):
        ui.home()
        frame = _open_from_home(ui, _mission_controls, "claims_mission_entry", MISSION_ENTRY, "任务奖励页")
    return _claim_all(ui, frame, _mission_controls, max_claims=16,
                      description="任务奖励一括领取", proof_regions=MISSION_PROGRESS)
