"""Navigation for map-style revival events with a front and back part."""

from __future__ import annotations

import cv2 as cv
import numpy as np

from pcrscript.game_ui import event_layout
from pcrscript.game_ui.screen import EventUIError, normalized
from pcrscript.run_session import clock as time

from core.pcr_revival_results import sweep_result, sweep_result_button


PART_SWITCH_REGIONS = ((11, 38, 100, 128), (612, 56, 710, 131))
GUIDE_SWITCH = (53, 75)
OPPOSITE_PART = {"前篇": "后篇", "后篇": "前篇"}


def guided_switch(screen):
    """Locate the highlighted switch with its upward arrow on the dimmed hub."""
    image = screen.image
    if image.shape[:2] != (540, 960):
        return None
    hsv = cv.cvtColor(image[:212, :101], cv.COLOR_BGR2HSV)
    icon = hsv[51:91, 33:74]
    white = (icon[:, :, 1] < 50) & (icon[:, :, 2] > 170)
    blue = cv.inRange(icon, (88, 75, 150), (127, 255, 255))
    ribbon = cv.inRange(hsv[93:120, 18:91], (0, 120, 130), (12, 255, 255))
    if (white.mean() < .50 or (blue > 0).mean() < .11 or (ribbon > 0).mean() < .35
            or image[140:230, 405:500].mean() > 106):
        return None

    arrow = cv.inRange(hsv[128:212, 22:85], (14, 65, 198), (41, 255, 255))
    _, _, stats, _ = cv.connectedComponentsWithStats(arrow)
    for x, y, width, height, area in stats[1:]:
        if not (36 <= width <= 51 and 48 <= height <= 71 and 950 <= area <= 1700):
            continue
        component = arrow[y:y + height, x:x + width]
        apex, head, stem = (np.count_nonzero(component[int(height * fraction)]) for fraction in (.10, .43, .80))
        if apex < head * .6 and head > width * .72 and stem < head * .6:
            return GUIDE_SWITCH
    return None


def switch_label(screen, ui=None):
    if event_layout.event_layout(screen) != "map":
        return None
    modal = r"扫荡券确认|一键扫荡确认|关卡一览|首领详情|BOSS详情|关卡详情|获得活动登录奖励|活动说明"
    if sweep_result(screen) or screen.find(modal, (100, 0, 855, 360)):
        return None
    for focused in ((False, True) if ui is not None else (False,)):
        matches = []
        for roi in PART_SWITCH_REGIONS:
            view = ui.read_region(screen, roi, classify=False) if focused else screen
            if (item := view.find(r"去[前后]篇", roi, exact=True)) and item.score >= .88:
                matches.append(item)
        if matches:
            return matches[0] if len(matches) == 1 else None
    return None


def current_part(screen, ui=None):
    """Identify a part by the reverse switch on a recognized map or hub."""
    if screen is None or (item := switch_label(screen, ui)) is None:
        return None
    return OPPOSITE_PART[normalized(item.text)[1:]]


def switch_part(runner, screen, part):
    """Request an observed switch and wait for the reverse label to appear."""
    ui = runner.ui
    label = switch_label(screen, ui) if screen is not None else None
    observed = OPPOSITE_PART[normalized(label.text)[1:]] if label else None
    if observed == part and not guided_switch(screen):
        return screen
    if part not in OPPOSITE_PART or observed != OPPOSITE_PART[part]:
        raise EventUIError(f"未核实复刻活动的{part}切换入口")
    x, y = label.center
    ui.click(guided_switch(screen) or (x, y - 26))
    for _ in range(35):
        runner.check_deadline()
        screen = ui.capture()
        if runner.entry_dialog(screen):
            continue
        if event_layout.map_dialogue(screen):
            ui.click((775, 495))
            continue
        observed = current_part(screen, ui)
        if observed == part:
            return screen
        if observed is None and runner.story_dialog(screen):
            continue
        time.sleep(.45)
    ui.save("revival_part_switch_unverified", screen)
    raise EventUIError(f"未确认已切换至复刻活动{part}")


def install_revival_navigation():
    """Install guide recovery for returning home and for entering a revival."""
    from pcrscript.tasks.task_revival_event import RevivalEventOnce

    original_exit = event_layout.navigation_exit
    original_entry = RevivalEventOnce.entry_dialog
    switching = 0

    def navigation_exit(screen):
        nonlocal switching
        if sweep_result(screen):
            return sweep_result_button(screen)
        if target := guided_switch(screen):
            switching = 40
            return target
        if switching:
            switching -= 1
            if event_layout.map_dialogue(screen):
                return (775, 495)
            if current_part(screen):
                switching = 0
            elif screen.find(r"剧情梗概|跳过这个剧情|跳过剧情吗|跳过这个视频", (200, 55, 800, 370)):
                return screen.find("跳过", (460, 300, 720, 500), exact=True)
            elif screen.find("语音|声音数据", (200, 55, 800, 400)):
                return screen.find("不下载|无语音|不含语音", (200, 230, 800, 500))
            elif screen.battle_dialogue():
                return (779, 493)
            elif screen.find(r"全文显示|快进|记录", (680, 70, 960, 380)):
                skip = screen.find("跳过", (700, 70, 960, 220), exact=True)
                if skip and not screen.gray_story_control(skip):
                    return skip
            elif not screen.find("主菜单", (780, 470, 960, 540)):
                menu = screen.find("菜单", (840, 0, 960, 100), exact=True)
                if menu:
                    return menu
        return original_exit(screen)

    def entry_dialog(runner, screen):
        if target := guided_switch(screen):
            runner.ui.save("revival_part_guide", screen)
            runner.ui.click(target)
            return True
        return original_entry(runner, screen)

    event_layout.navigation_exit = navigation_exit
    RevivalEventOnce.entry_dialog = entry_dialog
