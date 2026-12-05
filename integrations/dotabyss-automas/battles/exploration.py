"""Spend the shared free exploration attempts on green-stone rewards."""

from __future__ import annotations

import time

import cv2
import numpy as np

from .common import BattleError


HEADER = (85, 10, 220, 50)
LIST = "exploration_list"
TEAM = "exploration_team"
DETAIL = "exploration_detail"
DETAIL_HEADER = (520, 12, 250, 62)
MAX_SWIPES = 18
DAILY_ATTEMPTS = 3


def _team_tab(ui, frame):
    if ui.home_visible(frame):
        return ui.find("exploration_tab", frame, region=(900, 646, 126, 48))
    return None


def _list_entry(ui, frame):
    if ui.find(TEAM, frame, region=HEADER):
        return ui.find("exploration_entry", frame, region=(974, 472, 290, 68), threshold=.84)
    return None


def _open_list(ui):
    frame = ui.capture()
    if ui.find(LIST, frame, region=HEADER):
        return frame
    if not ui.find(TEAM, frame, region=HEADER):
        ui.home()
        ui.navigate(
            lambda current: _team_tab(ui, current),
            lambda current: ui.find(TEAM, current, region=HEADER),
            description="探索队页面",
        )

    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        frame = ui.capture()
        if ui.close_overlays(frame):
            continue
        if _list_entry(ui, frame):
            return ui.navigate(
                lambda current: _list_entry(ui, current),
                lambda current: ui.find(LIST, current, region=HEADER),
                description="探索任务列表",
            )
        time.sleep(.25)

    if ui.find(TEAM, ui.capture(), region=HEADER):
        return None
    raise BattleError("未能打开探索任务列表")


def _free_attempt_available(ui, frame, center):
    suffix = ui.find("exploration_attempt_suffix", frame,
                     region=(center + 10, 554, min(54, 1270 - center), 29), threshold=.84)
    if not suffix:
        raise BattleError("未能确认探索任务的免费次数")

    # The first digit of [N/3] is the shared count. A zero has a tall central hole.
    x, y, _, height = suffix
    glyph = cv2.cvtColor(frame[y:y + height, x - 13:x - 1], cv2.COLOR_BGR2GRAY)
    if int(glyph.max()) - int(glyph.min()) < 30:
        raise BattleError("未能读取探索任务的免费次数")
    _, ink = cv2.threshold(glyph, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
    contours, hierarchy = cv2.findContours(ink, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    if hierarchy is None or cv2.countNonZero(ink) < 7:
        raise BattleError("未能读取探索任务的免费次数")
    for contour, tree in zip(contours, hierarchy[0]):
        _, top, _, hole_height = cv2.boundingRect(contour)
        if tree[3] >= 0 and hole_height >= 6 and top < height // 2 < top + hole_height:
            return False
    return True


def _green_start(ui, frame):
    # The reward and the start button move together when the quest list scrolls.
    # Overlap the search regions so a button on a tile boundary is still found.
    for left in range(0, 1280, 300):
        start = ui.find("exploration_start", frame,
                        region=(left, 522, min(360, 1280 - left), 39))
        if not start:
            continue
        center = start[0] + start[2] // 2
        reward_left = center + 108
        if reward_left >= 1280 - 44:
            continue
        reward = ui.find("exploration_green_card", frame,
                         region=(reward_left, 128, min(100, 1280 - reward_left), 57), threshold=.84)
        if reward:
            return start, _free_attempt_available(ui, frame, center)
    return None


def _scroll_thumb(frame):
    # The light handle sits inside a dark track just under the cards.
    track = frame[648:660, 8:1272]
    lit_columns = np.flatnonzero((track.min(axis=2) >= 140).sum(axis=0) >= 2)
    if lit_columns.size < 48 or lit_columns[-1] - lit_columns[0] + 1 > lit_columns.size + 6:
        return None
    return int(lit_columns[0]) + 8, int(lit_columns[-1]) + 8


def _scroll(ui, direction, previous):
    # Short, slow swipes keep part of the previous set of cards in view.
    start, end = (910, 450) if direction > 0 else (450, 910)
    ui.swipe(start, 300, end, 300, duration=1050)
    observed = None
    deadline = time.monotonic() + 4
    while time.monotonic() < deadline:
        time.sleep(.25)
        frame = ui.capture()
        if not ui.find(LIST, frame, region=HEADER):
            continue
        thumb = _scroll_thumb(frame)
        if thumb is not None and (thumb[0] - previous[0]) * direction > 2:
            if observed is not None and abs(thumb[0] - observed[0]) <= 2:
                return frame
            observed = thumb
    raise BattleError("探索任务列表滑动后未能确认位置")


def _find_green_quest(ui, frame):
    for direction in (-1, 1):
        for _ in range(MAX_SWIPES):
            quest = _green_start(ui, frame)
            if quest is not None:
                return quest
            thumb = _scroll_thumb(frame)
            if thumb is None or (thumb[0] <= 12 if direction < 0 else thumb[1] >= 1267):
                break
            frame = _scroll(ui, direction, thumb)
        else:
            raise BattleError("探索任务列表扫描超时")
    return None


def _start_quest(ui, start):
    def start_button(frame):
        if not ui.find(LIST, frame, region=HEADER):
            return None
        quest = _green_start(ui, frame)
        if quest and quest[1] and abs(quest[0][0] - start[0]) <= 4:
            return quest[0]
        return None

    frame = ui.navigate(start_button, lambda current: ui.find(DETAIL, current, region=DETAIL_HEADER),
                        description="绿色石头探索任务详情")
    if not ui.find("exploration_green_detail", frame, region=(940, 140, 115, 100), threshold=.84):
        raise BattleError("探索任务详情未显示绿色石头奖励")

    skip = ui.find("exploration_skip", frame, region=(548, 624, 168, 55))
    if skip:
        ui.click_box(skip)
        ui.wait(("exploration_skip_prompt",), region=(470, 215, 340, 80))
        _, confirm = ui.wait(("exploration_confirm_skip",), region=(670, 470, 180, 65))
        ui.submit(confirm)
    else:
        sortie = ui.find("exploration_sortie", frame, region=(687, 624, 250, 55))
        if not sortie:
            raise BattleError("探索任务详情缺少可用的出击按钮")
        ui.submit(sortie)
    ui.battle(return_to=DETAIL)
    frame = ui.capture()
    if ui.find(DETAIL, frame, region=DETAIL_HEADER):
        # Skip results can leave the quest detail open over the list.
        _, close = ui.wait(("exploration_detail_close",), region=(1176, 13, 75, 65))
        ui.click_box(close)
        ui.wait((LIST, TEAM), region=HEADER)


def run(ui):
    for completed in range(DAILY_ATTEMPTS):
        frame = _open_list(ui)
        quest = _find_green_quest(ui, frame) if frame is not None else None
        if quest is None or not quest[1]:
            return "done" if completed else "skipped"
        _start_quest(ui, quest[0])
    return "done"
