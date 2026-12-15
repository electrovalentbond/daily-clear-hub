"""Recognize the tavern entrance and close the verified daily result screens."""

import cv2
import numpy as np

from .common import CONFIRM_TITLE, BattleError, template
from .tavern_campaign import campaign_confirmation, campaign_offer


OPENING_LABEL = (1100, 243, 134, 66)
REPLAY_TICKET = (1129, 279, 44, 37)
FREE_CONFIRM_TITLE = (591, 191, 98, 55)
FREE_CONFIRM_BODY = (460, 318, 357, 59)
FREE_CONFIRM_START = (659, 449, 168, 60)
FREE_CONFIRM_TAP = (688, 461, 111, 36)


def tavern_visible(ui, frame):
    return bool(
        ui.find_bright("tavern_scene_title", frame, region=(101, 14, 74, 48))
        and ui.find_bright("tavern_scene_operations", frame, region=(1095, 171, 131, 46))
    )


def replay_visible(ui, frame):
    return bool(
        ui.find_bright("tavern_scene_replay_done", frame, region=(455, 165, 360, 48))
        and ui.find_bright("tavern_scene_replay_cost", frame, region=(355, 282, 562, 61))
    )


def free_confirmation_visible(ui, frame):
    """Identify the prompt to start today's free tavern game."""
    return bool(
        ui.find_bright("tavern_scene_free_confirm_title", frame, region=FREE_CONFIRM_TITLE, threshold=.88)
        and ui.find_bright("tavern_scene_free_confirm_body", frame, region=FREE_CONFIRM_BODY,
                           threshold=.88)
        and not replay_visible(ui, frame)
    )


def free_confirmation_button(ui, frame):
    if not free_confirmation_visible(ui, frame):
        return None
    x, y, width, height = FREE_CONFIRM_START
    crop = frame[y:y + height, x:x + width]
    # Match both observed caption sizes in one channel to accommodate the changing gold fill.
    full_size = template("tavern_scene_free_confirm_start")[4:-4, 5:-5, 1]
    compact = cv2.resize(full_size, None, fx=.96, fy=.94, interpolation=cv2.INTER_LINEAR)
    tx, ty, tw, th = FREE_CONFIRM_TAP
    for ink in (full_size, compact):
        _, score, _, (left, top) = cv2.minMaxLoc(cv2.matchTemplate(
            crop[:, :, 1], ink, cv2.TM_CCOEFF_NORMED,
        ))
        if score < .87:
            continue
        label_height, label_width = ink.shape
        if (abs(x + left + label_width // 2 - (tx + tw // 2)) > 14
                or abs(y + top + label_height // 2 - (ty + th // 2)) > 10):
            continue
        hsv = cv2.cvtColor(crop[top:top + label_height, left:left + label_width], cv2.COLOR_BGR2HSV)
        gold = cv2.inRange(hsv, (13, 115, 185), (39, 255, 255))
        if np.count_nonzero(gold) >= .35 * gold.size:
            # Keep a fixed tap inside the verified button through small frame-to-frame shifts.
            return FREE_CONFIRM_TAP
    return None


def settlement_visible(ui, frame):
    return bool(ui.find_bright(
        "tavern_scene_settlement", frame, region=(750, 57, 310, 45), light=145,
    ))


def finished_today(ui, frame):
    return bool(
        tavern_visible(ui, frame)
        and ui.find("tavern_scene_paid", frame, region=OPENING_LABEL)
        and ui.find("tavern_scene_ticket", frame, region=REPLAY_TICKET)
    )


def start_button(ui, frame):
    """Find only the enabled 営業開始 button on the tavern's main screen."""
    if (not tavern_visible(ui, frame)
            or replay_visible(ui, frame)
            or ui.find_bright("common_exit_title", frame, region=CONFIRM_TITLE, threshold=.87)
            or ui.find("tavern_scene_paid", frame, region=OPENING_LABEL, threshold=.85)
            or ui.find("tavern_scene_ticket", frame, region=REPLAY_TICKET)):
        return None

    left, top, width, height = OPENING_LABEL
    blue, green, red = cv2.split(frame[top:top + height, left:left + width])
    ink = ((green < 150) & (red < 170)).astype(np.uint8) * 255
    gold = (blue < 125) & (green >= 150) & (red >= 225)
    # The game's native button glyphs also provide the exact shapes of 開 and 始.
    native = template("tavern_scene_free_glyphs")[:, :, 0]
    for glyphs in (native, cv2.resize(native, (83, 18))):
        _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(ink, glyphs, cv2.TM_CCOEFF_NORMED))
        if score < .52:
            continue

        height, width = glyphs.shape
        split = width // 2
        # 営業 is shared with the replay label. Verify 開始 independently.
        ending = ink[y:y + height, x + split:x + width]
        if cv2.matchTemplate(ending, glyphs[:, split:], cv2.TM_CCOEFF_NORMED)[0, 0] < .51:
            continue

        around_label = gold[max(y - 5, 0):y + height + 5, max(x - 8, 0):x + width + 8]
        if np.mean(around_label) >= .40:
            return left + x, top + y, width, height
    return None


def open_tavern(ui):
    def arrived(frame):
        return (tavern_visible(ui, frame) or free_confirmation_visible(ui, frame)
                or replay_visible(ui, frame) or settlement_visible(ui, frame)
                or campaign_offer(ui, frame) or campaign_confirmation(ui, frame))

    frame = ui.read_scene()
    if arrived(frame):
        return frame
    if not ui.home_visible(frame):
        ui.home()

    def entry_button(frame):
        if ui.home_visible(frame):
            return ui.find_bright("tavern_scene_tab", frame, region=(328, 609, 78, 94))
        return None

    return ui.navigate(entry_button, arrived, description="酒场入口")


def start_tavern(ui, active):
    """Start the free daily game and wait for the caller's verified turn scene."""
    frame = ui.navigate(
        lambda frame: start_button(ui, frame),
        lambda frame: active(frame) or free_confirmation_visible(ui, frame),
        description="酒场免费营业入口",
        timeout=22,
        submit=True,
        dismiss_popups=False,
    )
    if active(frame):
        return frame
    prompt_frames = button_frames = 0

    def confirm(frame):
        nonlocal prompt_frames, button_frames
        button = free_confirmation_button(ui, frame)
        if button:
            button_frames += 1
        if button or free_confirmation_visible(ui, frame):
            prompt_frames += 1
        return button

    try:
        return ui.navigate(confirm, active, description="免费营业确认后的出牌界面",
                           timeout=22, submit=True, dismiss_popups=False)
    except BattleError as exc:
        if exc.status in {"wrong_scene", "blocked"}:
            ui.report(f"免费营业确认检测到弹窗 {prompt_frames} 帧，可用按钮 {button_frames} 帧")
        raise


def skip_replay(ui):
    def cancel_button(frame):
        if replay_visible(ui, frame):
            return ui.find_bright("tavern_scene_cancel", frame, region=(385, 550, 155, 49))
        return None

    return ui.navigate(
        cancel_button, lambda frame: tavern_visible(ui, frame),
        description="关闭酒场付费再营业提示", dismiss_popups=False,
    )


def finish_tavern(ui):
    def next_button(frame):
        if settlement_visible(ui, frame):
            return ui.find_bright("tavern_scene_next", frame, region=(1155, 625, 95, 61))
        return None

    def arrived(frame):
        return tavern_visible(ui, frame) or replay_visible(ui, frame)

    def advance(frame):
        if campaign_offer(ui, frame):
            return (550, 456, 163, 48)  # Middle スキップ, never the adjacent 再営業.
        return next_button(frame)

    frame = ui.navigate(
        advance, lambda current: arrived(current) or campaign_confirmation(ui, current),
        description="酒场结算或活动追加营业", dismiss_popups=False,
    )
    if campaign_confirmation(ui, frame):
        ui.navigate(
            lambda current: (650, 526, 186, 48) if campaign_confirmation(ui, current) else None,
            lambda current: settlement_visible(ui, current),
            description="酒馆活动免费跳过 1/1 后的营业成绩", submit=True, dismiss_popups=False, timeout=25,
        )
        ui.report("已跳过酒馆活动追加的 1 次免费营业")
        frame = ui.navigate(next_button, arrived, description="酒馆活动结算后返回", dismiss_popups=False)
    return skip_replay(ui) if replay_visible(ui, frame) else frame
