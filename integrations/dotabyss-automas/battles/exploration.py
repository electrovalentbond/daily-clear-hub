"""Spend the shared free exploration attempts on campaign cards or green stones."""

from __future__ import annotations

import time

import cv2
import numpy as np

from .common import CLAIM_NEXT, BattleError, template
from .exploration_campaign import CAMPAIGN_ATTEMPTS, campaign_attempts, campaign_badges, campaign_cards, remaining_attempts
from .exploration_popups import BONUS_DISMISS_TAP, bonus_popup, event_detail_close
from .numbers import read_number


HEADER = (85, 10, 220, 50)
LIST = "exploration_list"
TEAM = "exploration_team"
DETAIL = "exploration_detail"
DETAIL_HEADER = (520, 12, 250, 62)
REWARD_HEADER = (0, 89, 1280, 37)
ENTRY = (974, 472, 290, 68)
ENTRY_TAP = (1060, 470, 124, 48)
NOTICE = (60, 210, 158, 397)
SKIP_BUTTON = (548, 624, 168, 55)
SKIP_TAP = (588, 635, 105, 27)
SKIP_PROMPT = (470, 215, 340, 80)
SKIP_COUNT = (550, 300, 177, 33)
SKIP_CONFIRM = (670, 470, 180, 65)
SKIP_CONFIRM_TAP = (694, 488, 98, 26)
MAX_SWIPES = 18
DAILY_ATTEMPTS = 3


class ExplorationEntryUnconfirmed(BattleError):
    """The initial exploration entry did not reach an unobstructed quest list."""


def _team_tab(ui, frame):
    if ui.home_visible(frame):
        return ui.find("exploration_tab", frame, region=(900, 646, 126, 48))
    return None


def _list_entry(ui, frame):
    if not ui.find_bright(TEAM, frame, region=HEADER):
        return None
    if ui.find("exploration_entry", frame, region=ENTRY, threshold=.84):
        return ENTRY_TAP
    if not ui.find("exploration_quest_notice", frame, region=NOTICE, threshold=.84):
        return None
    # The banner pulses in size. Match its caption at neighboring scales and keep the tap
    # inside the shared interior so the same control remains stable across frames.
    x, y, w, h = ENTRY
    panel = (cv2.cvtColor(frame[y:y + h, x:x + w], cv2.COLOR_BGR2GRAY) < 125).astype(np.uint8)
    text = cv2.cvtColor(template("exploration_entry_text"), cv2.COLOR_BGR2GRAY)
    for percent in range(90, 111, 2):
        scale = percent / 100
        caption = cv2.resize(text, None, fx=scale, fy=scale,
                             interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC)
        scores = cv2.matchTemplate(panel, (caption < 125).astype(np.uint8), cv2.TM_CCOEFF_NORMED)
        if scores.max() >= .82:
            return ENTRY_TAP
    return None


def _list_ready(ui, frame):
    return (ui.find_bright(LIST, frame, region=HEADER)
            and ui.find_bright("exploration_reward_label", frame, region=REWARD_HEADER, threshold=.86))


def _open_list(ui, *, initial=False):
    def enter(find_button, ready, description, *, entry_seen=False):

        def source(frame):
            nonlocal entry_seen
            # Initial entry deliberately ignores generic overlays. Only dismiss
            # the verified event details, then look for the original control again.
            if initial and (close := event_detail_close(ui, frame)):
                return close
            button = find_button(frame)
            entry_seen |= bool(button)
            return button

        try:
            return ui.navigate(source, lambda frame: (initial and bonus_popup(ui, frame)) or ready(frame),
                               description=description, dismiss_popups=not initial)
        except BattleError as exc:
            # With no screenshot of the first notice, require a clean destination before fighting.
            if initial and exc.status == "wrong_scene" and entry_seen:
                current = ui.capture()
                if not (find_button(current) or ready(current)):
                    raise ExplorationEntryUnconfirmed("探索入口未显示可操作的页面，跳过本项") from exc
            raise

    frame = ui.capture() if initial else ui.read_scene()
    if initial and bonus_popup(ui, frame):
        return frame
    if ui.find(LIST, frame, region=HEADER):
        return enter(lambda _frame: None, lambda current: _list_ready(ui, current),
                     "探索任务列表中的奖励", entry_seen=True)
    if not ui.find_bright(TEAM, frame, region=HEADER) and not event_detail_close(ui, frame):
        ui.home()
        frame = enter(lambda current: _team_tab(ui, current),
                      lambda current: ui.find_bright(TEAM, current, region=HEADER), "探索队页面")
        if initial and bonus_popup(ui, frame):
            return frame

    return enter(lambda current: _list_entry(ui, current), lambda current: _list_ready(ui, current),
                 "探索任务列表及其中的奖励")


def _read_attempts(ui, frame, label):
    x, y, width, height = label
    right = x + width
    # Match the label first, then read the two digits without the slash or brackets.
    limit_region = (right + 25, y + 1, 12, height - 1)
    if limit_region[0] + limit_region[2] > frame.shape[1]:
        return None
    if attempts := campaign_attempts(ui, frame, label):
        return attempts
    maximum = read_number(frame, limit_region, min_height=8, max_difference=.32)
    if maximum is None:
        # The slash can overlap the first column even at high contrast.
        maximum = read_number(frame, (right + 26, y + 1, 11, height - 1), min_height=8, max_difference=.26)
    if maximum is None:
        maximum = read_number(frame, limit_region, cutoff=.82, min_height=8)
    remaining = remaining_attempts(frame, right, y, height)
    if maximum == CAMPAIGN_ATTEMPTS:
        return remaining if remaining is None or remaining <= maximum else None, maximum
    if maximum == DAILY_ATTEMPTS and remaining is not None and remaining <= maximum:
        return remaining, maximum
    return None


def _daily_attempts(ui, frame):
    # The same counter appears on each card, regardless of its reward or Start button.
    normal_remaining, campaign_remaining = [], []
    for left in range(0, 1280, 300):
        label = ui.find("exploration_attempt_label", frame,
                        region=(left, 549, min(360, 1280 - left), 32), threshold=.86)
        if not label:
            continue
        center = label[0] + 58
        label_left = center + 104
        if label_left >= 1280 or not ui.find(
            "exploration_reward_label", frame,
            region=(label_left, 89, min(110, 1280 - label_left), 37), threshold=.86,
        ):
            continue
        if attempts := _read_attempts(ui, frame, label):
            remaining, maximum = attempts
            if maximum == CAMPAIGN_ATTEMPTS:
                campaign_remaining.append(remaining)
            else:
                normal_remaining.append(remaining)
    if campaign_remaining:
        known = (remaining for remaining in campaign_remaining if remaining is not None)
        return max(known, default=None), CAMPAIGN_ATTEMPTS
    return (max(normal_remaining), DAILY_ATTEMPTS) if normal_remaining else None


def _green_start(ui, frame):
    # Inspect rewards first, including when a card is only partly in the viewport.
    for left in range(0, 1280, 300):
        reward = ui.find("exploration_green_card", frame,
                         region=(left, 120, min(360, 1280 - left), 75), threshold=.84)
        if not reward:
            continue
        reward_center = reward[0] + reward[2] // 2
        label_left = max(0, reward_center - 55)
        if not ui.find("exploration_reward_label", frame,
                       region=(label_left, 89, min(110, 1280 - label_left), 37), threshold=.86):
            continue
        expected_center = reward_center - 156
        if expected_center < 27:
            continue  # The matching card control has not scrolled into view yet.
        start_left = max(0, expected_center - 45)
        start = ui.find("exploration_start", frame, region=(start_left, 516, 90, 47), threshold=.86)
        if not start:
            raise BattleError("已识别绿色石头奖励，未能核对同一张卡片的开始按钮", status="wrong_scene")
        center = start[0] + start[2] // 2
        label = ui.find("exploration_attempt_label", frame,
                        region=(max(0, center - 70), 549, 95, 32), threshold=.86)
        attempts = _read_attempts(ui, frame, label) if label else None
        if attempts is None:
            raise BattleError("未能读取探索任务的免费次数", status="wrong_scene")
        return start, attempts
    return None


def _scroll_thumb(frame):
    # The light handle sits inside a dark track just under the cards.
    track = frame[647:662, 8:1272]
    lit_columns = np.flatnonzero((track.min(axis=2) >= 132).sum(axis=0) >= 2)
    if lit_columns.size < 48 or lit_columns[-1] - lit_columns[0] + 1 > lit_columns.size + 6:
        return None
    return int(lit_columns[0]) + 8, int(lit_columns[-1]) + 8


def _scroll(ui, direction, previous):
    # Short, slow swipes keep part of the previous set of cards in view.
    start, end = (910, 450) if direction > 0 else (450, 910)
    for _ in range(2):
        source = ui.read_scene()
        if not _list_ready(ui, source) or _scroll_thumb(source) != previous:
            break
        ui.swipe(start, 300, end, 300, duration=1050)
        observed = None
        unchanged = True
        deadline = time.monotonic() + 4
        while time.monotonic() < deadline:
            time.sleep(.25)
            reading_started = time.monotonic()
            frame = ui.read_scene()
            deadline += time.monotonic() - reading_started
            thumb = _scroll_thumb(frame) if _list_ready(ui, frame) else None
            if thumb is None:
                unchanged = False
                continue
            moved = (thumb[0] - previous[0]) * direction
            if thumb != previous:
                unchanged = False
            if moved > 2:
                if observed is not None and abs(thumb[0] - observed[0]) <= 2:
                    if moved > .75 * (previous[1] - previous[0]):
                        raise BattleError("探索任务列表滑动跨度过大，无法确认已扫描所有卡片", status="wrong_scene")
                    return frame
                observed = thumb
        if not unchanged:
            break
    raise BattleError("探索任务列表滑动后未能确认位置", status="wrong_scene")


def _find_green_quest(ui, frame):
    for direction in (-1, 1):
        for _ in range(MAX_SWIPES):
            counts = _daily_attempts(ui, frame)
            if campaign_badges(ui, frame):
                return None, (None, CAMPAIGN_ATTEMPTS)
            if counts and (counts[0] == 0 or counts[1] == CAMPAIGN_ATTEMPTS):
                return None, counts
            quest = _green_start(ui, frame)
            if quest is not None:
                return quest
            thumb = _scroll_thumb(frame)
            if thumb is None:
                raise BattleError("未能读取探索列表的滚动条，无法确认所有卡片均已扫描", status="wrong_scene")
            if thumb[0] <= 12 if direction < 0 else thumb[1] >= 1267:
                break
            frame = _scroll(ui, direction, thumb)
        else:
            raise BattleError("探索任务列表扫描超时", status="wrong_scene")
    return None, None


def _rightmost_campaign(ui, frame):
    cards = campaign_cards(ui, frame)
    if not cards:
        return None
    start, label = cards[0]
    counts = _read_attempts(ui, frame, label) if label else None
    if start is None or counts is None or counts[0] is None or counts[1] != CAMPAIGN_ATTEMPTS:
        raise BattleError("未能核对最右侧活动委托的开始按钮和免费次数", status="wrong_scene")
    return start, counts


def _find_campaign_quest(ui, frame):
    # Move to the right edge before considering any card. Scan left only if necessary.
    for direction in (1, -1):
        for swipes in range(MAX_SWIPES + 1):
            if _daily_attempts(ui, frame) == (0, CAMPAIGN_ATTEMPTS):
                return None, (0, CAMPAIGN_ATTEMPTS)
            thumb = _scroll_thumb(frame)
            if thumb is None:
                raise BattleError("未能确认探索活动列表的滚动位置", status="wrong_scene")
            at_right = thumb[1] >= 1267
            if (at_right or direction < 0) and (quest := _rightmost_campaign(ui, frame)):
                start, counts = quest
                return (start if counts[0] > 0 else None), counts
            at_edge = at_right if direction > 0 else thumb[0] <= 12
            if at_edge:
                break
            if swipes == MAX_SWIPES:
                raise BattleError("探索活动列表扫描超时", status="wrong_scene")
            frame = _scroll(ui, direction, thumb)
    return None, None


def _campaign_spent(ui, frame, previous):
    if _list_ready(ui, frame) and (counts := _daily_attempts(ui, frame)):
        remaining, limit = counts
        return limit == CAMPAIGN_ATTEMPTS and remaining is not None and remaining < previous
    return False


def _green_detail(ui, frame):
    return (ui.find_bright(DETAIL, frame, region=DETAIL_HEADER)
            and ui.find("exploration_green_detail", frame, region=(940, 140, 115, 100), threshold=.84))


def _gold_control(ui, frame, name, region):
    box = ui.find(name, frame, region=region)
    if box:
        x, y, w, h = box
        blue, green, red = np.median(frame[y:y + h, x:x + w], axis=(0, 1))
        if blue < 90 and green >= 153 and red >= 225:
            return box
    return None


def _skip_confirmation_button(ui, frame):
    if not ui.find_bright("exploration_skip_prompt", frame, region=SKIP_PROMPT):
        return None
    # The same gold caption has two widths. Keep the input target stable across both.
    if (_gold_control(ui, frame, "exploration_confirm_skip", SKIP_CONFIRM)
            or _gold_control(ui, frame, "interception_skip_confirm_alt", SKIP_CONFIRM)):
        return SKIP_CONFIRM_TAP
    return None


def _skip_caption(frame):
    x, y, w, h = SKIP_BUTTON
    area = cv2.cvtColor(frame[y:y + h, x:x + w], cv2.COLOR_BGR2GRAY)
    caption = cv2.cvtColor(template("exploration_skip"), cv2.COLOR_BGR2GRAY)
    # Native details use the same caption at slightly different font sizes.
    for percent in (100, 98, 96, 94, 92, 90, 102, 104, 106, 108, 110):
        scale = percent / 100
        resized = caption if percent == 100 else cv2.resize(
            caption, None, fx=scale, fy=scale,
            interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC,
        )
        _, score, _, (left, top) = cv2.minMaxLoc(cv2.matchTemplate(area, resized, cv2.TM_CCOEFF_NORMED))
        if score >= .86:
            height, width = resized.shape
            return x + left, y + top, width, height
    return None


def _detail_action(ui, frame, *, verify_detail=_green_detail):
    if not verify_detail(ui, frame):
        return None, None

    # In three-button details, the central Skip label can be white or muted gray.
    if box := _skip_caption(frame):
        x, y, width, height = box
        blue, green, red = np.median(frame[y:y + height, x:x + width], axis=(0, 1))
        if min(blue, green, red) >= 193 or (blue < 90 and green >= 153 and red >= 225):
            # Keep the tap stable even if two captures match different caption scales.
            return "skip", SKIP_TAP
        if 140 <= blue <= 177 and 130 <= green <= 167 and 120 <= red <= 157:
            if sortie := _gold_control(ui, frame, "exploration_sortie", (790, 624, 145, 55)):
                return "disabled_skip", sortie
        return None, None

    # With no Skip at all, both Cancel and Sortie move toward the middle.
    if (ui.find_bright("exploration_no_skip_cancel", frame, region=(459, 624, 173, 55))
            and (sortie := _gold_control(ui, frame, "exploration_sortie", (685, 624, 119, 55)))):
        return "no_skip", sortie
    return None, None


def _wait_detail_action(ui, verify_detail):
    deadline = time.monotonic() + 8
    previous = None
    seen_at = None
    while time.monotonic() < deadline:
        reading_started = time.monotonic()
        frame = ui.read_scene()
        now = time.monotonic()
        deadline += now - reading_started
        action = _detail_action(ui, frame, verify_detail=verify_detail)[0]
        if action != previous:
            previous = action
            seen_at = now
        elif action and now - seen_at >= 1:
            return action
        time.sleep(.25)
    raise BattleError("未能确认探索详情可跳过或允许直接出击", status="wrong_scene")


def _start_quest(ui, start, *, campaign_count=None):
    def visible_detail(ui, frame):
        return ui.find_bright(DETAIL, frame, region=DETAIL_HEADER)

    verify_detail = visible_detail if campaign_count is not None else _green_detail
    quest_name = "活动委托" if campaign_count is not None else "绿色石头探索任务"

    def start_button(frame):
        if not _list_ready(ui, frame):
            return None
        quest = _rightmost_campaign(ui, frame) if campaign_count is not None else _green_start(ui, frame)
        if quest and abs(quest[0][0] - start[0]) <= 4:
            remaining, limit = quest[1]
            if campaign_count is not None and quest[1] == (campaign_count, CAMPAIGN_ATTEMPTS):
                return quest[0]
            if campaign_count is None and limit == DAILY_ATTEMPTS and remaining > 0:
                return quest[0]
        return None

    frame = ui.navigate(start_button, lambda current: visible_detail(ui, current), description=f"{quest_name}详情")
    if campaign_count is None and not _green_detail(ui, frame):
        raise BattleError("探索任务详情未显示绿色石头奖励", status="wrong_scene")

    action = _wait_detail_action(ui, verify_detail)

    def detail_button(current):
        current_action, button = _detail_action(ui, current, verify_detail=verify_detail)
        return button if current_action == action else None

    def skip_prompt(current):
        return ui.find_bright("exploration_skip_prompt", current, region=SKIP_PROMPT)

    if action == "skip":
        prompt = ui.navigate(detail_button, skip_prompt, description=f"{quest_name}跳过确认")
        x, y, w, h = SKIP_COUNT
        # Compare the counter lettering independently of the scene behind the dialog.
        remaining = prompt[y:y + h, x:x + w].min(axis=2) >= 200

        def enter(current):
            count = current[y:y + h, x:x + w].min(axis=2) >= 200
            if np.array_equal(count, remaining):
                return _skip_confirmation_button(ui, current)
            return None

    else:
        enter = detail_button

    if action == "skip" and campaign_count is not None:
        def skipped(current):
            return (_campaign_spent(ui, current, campaign_count)
                    or ui.find_bright("common_claim_next", current, region=CLAIM_NEXT, threshold=.85))

        frame = ui.navigate(enter, skipped, description=f"{quest_name}跳过结算", timeout=30, submit=True)
        if _campaign_spent(ui, frame, campaign_count):
            return
        ui.battle(return_to=DETAIL)
    else:
        ui.battle(start=enter, return_to=DETAIL)
    frame = ui.read_scene()
    if ui.find_bright(DETAIL, frame, region=DETAIL_HEADER):
        def close_detail(current):
            if ui.find_bright(DETAIL, current, region=DETAIL_HEADER):
                return ui.find("exploration_detail_close", current, region=(1176, 13, 75, 65))
            return None

        # Skip results can leave the quest detail open over the list.
        ui.navigate(close_detail, lambda current: ui.find_bright(LIST, current, region=HEADER)
                    or ui.find_bright(TEAM, current, region=HEADER), description="关闭探索详情后的列表")


def _campaign_popup_button(ui, frame):
    return BONUS_DISMISS_TAP if bonus_popup(ui, frame) else None


def _run_campaign(ui, frame):
    ui.task_popup_button = lambda current: _campaign_popup_button(ui, current)
    for completed in range(CAMPAIGN_ATTEMPTS):
        start, counts = _find_campaign_quest(ui, frame)
        if counts == (0, CAMPAIGN_ATTEMPTS):
            ui.report("探索活动的当日免费次数已用完")
            return "done" if completed else "skipped"
        if start is None:
            ui.report("已检查探索列表，没有可做的活动委托")
            return "done" if completed else "skipped"

        remaining, _ = counts
        _start_quest(ui, start, campaign_count=remaining)
        _open_list(ui)
        frame = ui.navigate(lambda _: None, lambda current: _campaign_spent(ui, current, remaining),
                            description="活动委托结算后的免费次数")
    return "done"


def run(ui):
    try:
        frame = _open_list(ui, initial=True)
    except ExplorationEntryUnconfirmed as exc:
        ui.report(str(exc))
        return "skipped"
    if bonus_popup(ui, frame):
        ui.task_popup_button = lambda current: _campaign_popup_button(ui, current)
        ui.report("进入探索时显示活动提示，跳过本项")
        return "skipped"

    for completed in range(DAILY_ATTEMPTS):
        start, counts = _find_green_quest(ui, frame)
        if counts and counts[1] == CAMPAIGN_ATTEMPTS:
            return _run_campaign(ui, ui.read_scene())
        if counts and counts[0] == 0:
            ui.report("探索任务的当日免费次数已用完")
            return "done"
        if start is None:
            ui.report("已检查探索列表，没有发现奖励为绿色石头的任务")
            return "done" if completed else "skipped"
        _start_quest(ui, start)
        if completed + 1 < DAILY_ATTEMPTS:
            frame = _open_list(ui)
    return "done"
