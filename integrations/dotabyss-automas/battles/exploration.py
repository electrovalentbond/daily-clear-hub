"""Spend the shared free exploration attempts on green-stone rewards."""

from __future__ import annotations

import time

import cv2
import numpy as np

from .common import BattleError, template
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
SKIP_PROMPT = (470, 215, 340, 80)
SKIP_COUNT = (550, 300, 177, 33)
MAX_SWIPES = 18
DAILY_ATTEMPTS = 3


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


def _open_list(ui):
    frame = ui.capture()
    if ui.find_bright(LIST, frame, region=HEADER):
        return ui.navigate(lambda _frame: None, lambda current: _list_ready(ui, current),
                           description="探索任务列表中的奖励")
    if not ui.find_bright(TEAM, frame, region=HEADER):
        ui.home()
        ui.navigate(
            lambda current: _team_tab(ui, current),
            lambda current: ui.find_bright(TEAM, current, region=HEADER),
            description="探索队页面",
        )

    return ui.navigate(lambda current: _list_entry(ui, current), lambda current: _list_ready(ui, current),
                       description="探索任务列表及其中的奖励")


def _free_attempts(ui, frame, center):
    suffix = ui.find("exploration_attempt_suffix", frame,
                     region=(center + 10, 554, min(54, 1270 - center), 29), threshold=.84)
    if not suffix:
        return None
    x, y, _, height = suffix
    remaining = read_number(frame, (x - 13, y, 11, height), min_height=8, max_difference=.26)
    return remaining if remaining in range(DAILY_ATTEMPTS + 1) else None


def _daily_attempts_spent(ui, frame):
    # The [N/3] counter is shared across cards, regardless of their reward.
    exhausted = False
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
        remaining = _free_attempts(ui, frame, center)
        if remaining:
            return False
        exhausted = exhausted or remaining == 0
    return exhausted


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
        remaining = _free_attempts(ui, frame, center)
        if remaining is None:
            raise BattleError("未能读取探索任务的免费次数", status="wrong_scene")
        return start, remaining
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
        ui.swipe(start, 300, end, 300, duration=1050)
        observed = None
        unchanged = True
        deadline = time.monotonic() + 4
        while time.monotonic() < deadline:
            time.sleep(.25)
            frame = ui.capture()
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
    return None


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


def _start_quest(ui, start):
    def start_button(frame):
        if not _list_ready(ui, frame):
            return None
        quest = _green_start(ui, frame)
        if quest and quest[1] and abs(quest[0][0] - start[0]) <= 4:
            return quest[0]
        return None

    frame = ui.navigate(start_button, lambda current: ui.find_bright(DETAIL, current, region=DETAIL_HEADER),
                        description="绿色石头探索任务详情")
    if not _green_detail(ui, frame):
        raise BattleError("探索任务详情未显示绿色石头奖励", status="wrong_scene")

    def skip_button(current):
        if _green_detail(ui, current):
            return ui.find_bright("exploration_skip", current, region=(548, 624, 168, 55))
        return None

    def skip_prompt(current):
        return ui.find_bright("exploration_skip_prompt", current, region=SKIP_PROMPT)

    if skip_button(frame):
        prompt = ui.navigate(skip_button, skip_prompt, description="绿色石头探索的跳过确认")
        x, y, w, h = SKIP_COUNT
        remaining = prompt[y:y + h, x:x + w].copy()

        def enter(current):
            if skip_prompt(current) and np.array_equal(current[y:y + h, x:x + w], remaining):
                return _gold_control(ui, current, "exploration_confirm_skip", (670, 470, 180, 65))
            return None

    else:
        def enter(current):
            if _green_detail(ui, current):
                return _gold_control(ui, current, "exploration_sortie", (687, 624, 250, 55))
            return None

    ui.battle(start=enter, return_to=DETAIL)
    frame = ui.capture()
    if ui.find_bright(DETAIL, frame, region=DETAIL_HEADER):
        def close_detail(current):
            if ui.find_bright(DETAIL, current, region=DETAIL_HEADER):
                return ui.find("exploration_detail_close", current, region=(1176, 13, 75, 65))
            return None

        # Skip results can leave the quest detail open over the list.
        ui.navigate(close_detail, lambda current: ui.find_bright(LIST, current, region=HEADER)
                    or ui.find_bright(TEAM, current, region=HEADER), description="关闭探索详情后的列表")


def run(ui):
    for completed in range(DAILY_ATTEMPTS):
        frame = _open_list(ui)
        if _daily_attempts_spent(ui, frame):
            ui.report("探索任务的当日免费次数已用完")
            return "done"
        quest = _find_green_quest(ui, frame)
        if quest is None:
            ui.report("已检查探索列表，没有发现奖励为绿色石头的任务")
            return "done" if completed else "skipped"
        if not quest[1]:
            ui.report("探索任务的当日免费次数已用完")
            return "done"
        _start_quest(ui, quest[0])
    return "done"
