"""Sweep unlocked Very Hard bosses in the current revival map."""

from __future__ import annotations

import cv2

from pcrscript.game_ui.event_layout import event_layout, legacy_hub
from pcrscript.game_ui.screen import EventUIError, normalized
from pcrscript.tasks import BaseTask

from core.pcr_revival_sweep import MapHardSweep, enter_active_revival


VH = r"高难(?:度)?|非常困难|(?i:VERYHARD)"
SWEEP_ONE = r"(?:击败|击破|讨伐|扫荡)[1一](?:只|次)|使用[1一]张(?:扫荡券)?"
SWEEP_CONFIRMATION = r"扫荡券确认|扫荡确认"
SWEEP_RESULT = r"扫荡结果|扫荡券使用结果|扫荡完成"
# The legacy CN client spends 30 boss tickets for one Very Hard sweep.
BOSS_TICKET_COST = 30
VH_BADGE = (170, 22, 425, 72)
BOSS_PANE = (675, 135, 940, 307)
MAP_BOSS_LABELS = (0, 120, 960, 380)
LOCKED_VH = object()
TICKET_BEFORE = (831, 412, 875, 439)
TICKET_AFTER = (884, 412, 928, 439)
SWEEP_TICKETS = (795, 318, 855, 345)
TICKET_LABEL = r"首领挑战券(?:数量|持有数)?|(?i:BOSS)券(?:数量|持有数)?"
TICKET_ROW = (580, 393, 815, 459)
SWEEP_TICKET_LABEL = r"券|扫荡券(?:数量|持有数)?"
SWEEP_TICKET_ROW = (580, 312, 745, 350)
DAILY_COUNTER = (600, 15, 950, 494)
DAILY_COUNTER_CROPS = ((596, 380, 950, 442), (619, 18, 950, 113))
SWEEP_CONTROL = (672, 320, 875, 415)
SWEEP_CONTROL_CROP = (698, 343, 850, 400)
# The CN 202611302102 master data gives the two bosses separate daily limits
# in hatsune_boss (1017403 / 1017503), even though hatsune_item uses shared tickets.
STARLIGHT_REVIVAL_IDS = frozenset({10174, 10175})
STARLIGHT_BOSSES = {"前篇": "喧闹巨兔", "后篇": "纠葛的盆栽宝宝"}
BOSS_NAME = (250, 230, 470, 270)


def high_confidence(screen, pattern, region):
    item = screen.find(pattern, region, exact=True)
    return item if item is not None and item.score >= .90 else None


def read_daily_counter(screen):
    region = DAILY_COUNTER
    if high_confidence(screen, r"今日已(?:讨伐|击败)|(?:当日|今日)(?:挑战|扫荡)次数已用完", region):
        return 0
    label = r"(?:今日)?剩余(?:挑战|扫荡|讨伐)(?:次数|只数|数)"
    counter = high_confidence(screen, label + r"[:：]?[01]/1", region)
    if counter is not None:
        return int(normalized(counter.text)[-3])
    anchor = high_confidence(screen, label + r"[:：]?", region)
    if anchor is not None:
        x, y = anchor.center
        row = high_confidence(screen, r"[01]/1", (x + 35, y - 12, 950, y + 12))
        if row is not None:
            return int(normalized(row.text)[0])
    return None


def remaining_today(screen, ui=None):
    """Only a labelled daily counter can establish the remaining attempts."""
    value = read_daily_counter(screen)
    if value is None and ui is not None:
        for roi in DAILY_COUNTER_CROPS:
            value = read_daily_counter(ui.read_region(screen, roi, classify=False))
            if value is not None:
                break
    return value


def sweep_button(ui, screen, remaining):
    label = SWEEP_ONE + (r"|扫荡" if remaining == 1 else "")
    button = high_confidence(screen, label, SWEEP_CONTROL)
    if button is None:
        for roi in (SWEEP_CONTROL_CROP, SWEEP_CONTROL):
            button = high_confidence(ui.read_region(screen, roi, classify=False), label, roi)
            if button is not None:
                break
    return button


def ticket_balance_regions(screen, y, *, sweep_tickets=False):
    if sweep_tickets:
        left, right = (749, 832), (851, 922)
        search_x, start_x = 826, 749
    else:
        left, right = (TICKET_BEFORE[0], TICKET_BEFORE[2]), (TICKET_AFTER[0], TICKET_AFTER[2])
        search_x, start_x = 845, 800
    image = getattr(screen, "image", None)
    if image is not None:
        # The orange arrow moves with the layout. Split at its edges so neither
        # crop cuts off a digit or includes text from the other balance.
        blue, green, red = image[y - 10:y + 11, search_x:920].astype("int16").transpose(2, 0, 1)
        orange = (red >= 190) & (green >= 70) & (green <= 207) & (red - green >= 40) & (green - blue >= 28)
        columns = (orange.sum(axis=0) >= 2).nonzero()[0]
        if 3 <= len(columns) <= 18 and columns[-1] - columns[0] < 18:
            left = (start_x, search_x + int(columns[0]) - 2)
            right = (search_x + int(columns[-1]) + 2, 922 if sweep_tickets else 950)
    return ((left[0], y - 13, left[1], y + 14), (right[0], y - 13, right[1], y + 14))


def balance_pair(ui, screen, regions):
    before_roi, after_roi = regions
    before, after = (ui.number(ui.read_region(screen, roi, classify=False), roi) for roi in regions)
    if after is None and after_roi[0] < 910 < after_roi[2]:
        # An emulator key hint can cover the right edge of the balance row.
        x1, y1, _, y2 = after_roi
        inner = (x1, y1 + 3, 920, y2 - 3)
        after = ui.number(ui.read_region(screen, inner, classify=False), inner)
    return before, after


def sweep_preview(ui, screen, ticket_label=None):
    """Read the current and projected ticket counts from the boss panel."""
    # The full-frame recognizer can merge balances on both sides of the arrow
    # into a single high-confidence string such as 5525 for 55 → 25.
    regions = ticket_balance_regions(screen, ticket_label.center[1]) if ticket_label else (TICKET_BEFORE, TICKET_AFTER)
    before, after = balance_pair(ui, screen, regions)
    sweep_label = high_confidence(screen, SWEEP_TICKET_LABEL, SWEEP_TICKET_ROW)
    if sweep_label is None:
        view = ui.read_region(screen, SWEEP_TICKET_ROW, classify=False)
        sweep_label = high_confidence(view, SWEEP_TICKET_LABEL, SWEEP_TICKET_ROW)
    if sweep_label is not None:
        regions = ticket_balance_regions(screen, sweep_label.center[1], sweep_tickets=True)
        sweep_before, sweep_after = balance_pair(ui, screen, regions)
    else:
        sweep_before = ui.number(ui.read_region(screen, SWEEP_TICKETS, classify=False), SWEEP_TICKETS)
        sweep_after = None
    return before, after, sweep_before, sweep_after


def verified_split_boss(runner, screen, part):
    event_id = getattr(getattr(runner, "event", None), "extras", {}).get("event_id")
    name = STARLIGHT_BOSSES.get(part) if event_id in STARLIGHT_REVIVAL_IDS else None
    if name is None:
        return None
    pattern = name + r"(?:等级[.:：]?90)?"
    if high_confidence(screen, pattern, BOSS_NAME):
        return name
    view = runner.ui.read_region(screen, BOSS_NAME, classify=False)
    return name if high_confidence(view, pattern, BOSS_NAME) else None


def confirmation(screen):
    return high_confidence(screen, SWEEP_CONFIRMATION, (275, 104, 690, 207))


def result(screen):
    return high_confidence(screen, SWEEP_RESULT, (265, 14, 700, 155)) or (
        high_confidence(screen, r"扫荡完成[!！]?", (320, 130, 640, 205))
        and high_confidence(screen, r"[1一]只击破", (360, 195, 600, 245))
    )


def boss_detail(screen):
    return high_confidence(screen, r"(?:BOSS|首领)详情", (15, 10, 310, 80))


def result_button(screen):
    return high_confidence(screen, r"全部跳过|跳过完毕|跳过|确认|确定|关闭|下一步|OK", (375, 400, 945, 530))


def revival_page(screen):
    return not (boss_detail(screen) or confirmation(screen) or result(screen)) and event_layout(screen) == "map"


def locked_vh_node(screen):
    """A gold padlock replaces the actionable VH sprite on the hard map."""
    label = high_confidence(screen, VH, MAP_BOSS_LABELS)
    image = getattr(screen, "image", None)
    if label is None or image is None or not revival_page(screen) or legacy_hub(screen):
        return False
    x, y = label.center
    # Anchor to the difficulty badge, since the two maps can scroll independently.
    chip = image[y - 58:y - 12, max(0, x - 26):x + 26]
    if chip.shape[:2] != (46, 52):
        return False
    blue, green, red = chip.astype("int16").transpose(2, 0, 1)
    gold = (red >= 145) & (red > green + 10) & (green > blue + 40)
    # Require both the body and a dark keyhole in its lower centre. The
    # appearance ribbon and stage stars also have gold pixels near the label.
    for left, top, width, height, area in cv2.connectedComponentsWithStats(gold.astype("uint8"))[2][1:]:
        if not (33 <= width <= 43 and 30 <= height <= 42 and 540 <= area <= 930):
            continue
        cx, cy = left + width // 2, top + height - 14
        centre = chip[cy - 5:cy + 6, cx - 3:cx + 3]
        if ((centre.max(axis=2) < 85).mean() >= .60
                and gold[cy - 5:cy + 5, cx - 11:cx - 5].mean() >= .80
                and gold[cy - 5:cy + 5, cx + 5:cx + 11].mean() >= .80):
            return True
    return False


def detail_cancel(screen):
    return high_confidence(screen, "取消", (550, 425, 775, 510))


def close_detail(ui, screen):
    cancel = detail_cancel(screen)
    if not cancel:
        raise EventUIError("首领详情关闭按钮无法识别")
    ui.click(cancel)
    ui.wait(revival_page, "返回复刻首领列表或活动地图", timeout=8)


class SweepVeryHardBoss(BaseTask):
    def open_from_hub(self, ui, screen):
        # Keep scrolling inside the boss list and away from other cards.
        for index in range(4):
            if not legacy_hub(screen):
                raise EventUIError("未核实复刻活动首领列表")
            if name := high_confidence(screen, VH, BOSS_PANE):
                x, y = name.center
                if cost := high_confidence(screen, r"[1-9]\d{0,2}张来挑战", (x + 45, y - 14, 935, y + 14)):
                    if int(normalized(cost.text).split("张")[0]) != BOSS_TICKET_COST:
                        raise EventUIError("高难首领列表的挑战券消耗与旧版扫荡规则不符")
                ui.click(name)
                return self.wait_detail(ui)
            if index < 3:
                ui.swipe((820, 285), (820, 145), duration=400)
                screen = ui.capture()
        return None

    def open_vh(self, runner):
        ui = runner.ui
        screen = ui.capture()
        scanned_hub = legacy_hub(screen)
        if scanned_hub and (detail := self.open_from_hub(ui, screen)) is not None:
            return detail

        hard = MapHardSweep(runner)
        screen = hard.open_hard()
        if not revival_page(screen) or legacy_hub(screen):
            raise EventUIError("未核实复刻困难地图")
        if locked_vh_node(screen):
            return LOCKED_VH
        if name := high_confidence(screen, VH, MAP_BOSS_LABELS):
            x, y = name.center
            appearance = high_confidence(
                screen, r"第[1-9]\d*只出现[!！]?", (max(0, x - 65), y - 85, min(960, x + 65), y - 25),
            )
            # The appearance ribbon can cover the usual point above the difficulty badge.
            target = (x, appearance.center[1] - 55 if appearance else y - 60)
            ui.click(target)
            stable = 0
            retried = False

            def retry_map(frame):
                nonlocal stable, retried
                if retried:
                    return
                badge = high_confidence(frame, VH, MAP_BOSS_LABELS)
                if (not badge or abs(badge.center[0] - x) > 8 or abs(badge.center[1] - y) > 8
                        or not revival_page(frame) or legacy_hub(frame) or not hard.on_hard_tab(frame)
                        or not high_confidence(frame, "讨伐证交换", (700, 360, 960, 480))
                        or frame.find("取消|确认|确定|购买|恢复|加载中|连接中", (0, 0, 960, 540))):
                    stable = 0
                    return
                stable += 1
                if stable == 3:
                    retried = True
                    runner.log("仍在复刻困难地图，重新点击高难首领一次")
                    # Try the sprite between the ribbon and difficulty badge.
                    bx, by = badge.center
                    ui.click((bx, by - 35 if appearance else by - 85))

            return self.wait_detail(ui, handle=retry_map)
        if not scanned_hub:
            return self.open_from_hub(ui, hard.map.hub())
        return None

    @staticmethod
    def wait_detail(ui, *, handle=None):
        # A map transition may finish drawing the lock only after tapping.
        screen = ui.wait(lambda s: boss_detail(s) or locked_vh_node(s), "打开复刻高难首领详情",
                         timeout=12, handle=handle)
        if not boss_detail(screen):
            return LOCKED_VH
        badge = high_confidence(screen, VH, VH_BADGE)
        if not badge:
            badge = high_confidence(ui.read_region(screen, VH_BADGE), VH, VH_BADGE)
        if not badge:
            raise EventUIError("首领详情未确认高难（VH）标签")
        return screen

    @staticmethod
    def settle(ui):
        screen = ui.wait(lambda frame: result(frame) or (
            boss_detail(frame) and high_confidence(frame, VH, VH_BADGE) and remaining_today(frame, ui) == 0
        ), "核对高难首领扫荡结果", timeout=30)
        ui.save("vh_sweep_result", screen)

        def ready(frame):
            # BOSS详情 remains readable behind the receipt and between animation frames.
            if result(frame):
                return result_button(frame)
            return revival_page(frame) or (boss_detail(frame) and detail_cancel(frame))

        for clicks in range(7):
            screen = ui.wait(ready, "核对高难扫荡回执或首领详情关闭按钮", timeout=10)
            if not result(screen):
                if boss_detail(screen):
                    close_detail(ui, screen)
                return
            if clicks == 6:
                raise EventUIError("高难扫荡回执未关闭")
            ui.click(result_button(screen))

    def run(self):
        self.report_progress("进入当前复刻活动")
        runner = enter_active_revival(self.robot)
        if runner is None:
            return {"status": "unavailable", "reason": "当前没有可进入的复刻活动"}

        from core.pcr_revival_sweep import run_in_revival_parts

        def sweep_part(part, previous):
            earlier = next((report for report in previous.values() if report.get("swept")), None)
            return self.sweep_current_part(
                runner, part=part, require_daily_counter=earlier is not None,
                previous_boss=earlier.get("boss_name") if earlier else None,
            )

        reports = run_in_revival_parts(runner, sweep_part)
        if "当前活动" in reports:
            return reports["当前活动"]
        swept = sum(report.get("swept", 0) for report in reports.values())
        for report in reports.values():
            if report["status"] not in {"complete", "already_complete", "unavailable"}:
                return {**report, "swept": swept, "parts": reports}
        if swept:
            return {"status": "complete", "swept": swept, "parts": reports}
        if any(report["status"] == "already_complete" for report in reports.values()):
            return {"status": "already_complete", "parts": reports}
        reason = "；".join(f"{part} {report['reason']}" for part, report in reports.items() if report.get("reason"))
        return {"status": "unavailable", "reason": reason, "parts": reports}

    def sweep_current_part(self, runner, *, part=None, require_daily_counter=False, previous_boss=None):
        ui = runner.ui
        if runner.layout != "map":
            return {"status": "unavailable", "reason": "当前活动不是带首领挑战券的旧版复刻地图"}

        self.report_progress("核对高难首领扫荡条件")
        submitted = False
        prefix = f"复刻高难首领（{part or '当前活动'}）："
        try:
            screen = self.open_vh(runner)
            if screen is None:
                return {"status": "unavailable", "reason": "当前复刻页面未发现高难首领"}
            button = None
            for attempt in range(2):
                if screen is LOCKED_VH:
                    return {"status": "unavailable", "reason": "地图高难首领显示金锁，当前不可挑战，跳过本篇首领"}
                remaining = remaining_today(screen, ui)
                boss_name = verified_split_boss(runner, screen, part)
                if remaining == 0:
                    break
                different_boss = (boss_name is not None and previous_boss in STARLIGHT_BOSSES.values()
                                  and boss_name != previous_boss)
                daily_verified = not require_daily_counter or remaining == 1 or different_boss
                button = sweep_button(ui, screen, remaining)
                if button is not None and screen.blue_button(button) and daily_verified:
                    break
                if attempt == 0:
                    screen = self.wait_detail(ui)
            counter = "未读取到剩余讨伐数" if remaining is None else f"剩余讨伐数 {remaining}/1"
            identity = boss_name or "详情"
            if remaining == 0:
                runner.log(f"{prefix}{identity}，{counter}")
            elif button is not None:
                control = "可用" if screen.blue_button(button) else "不可用"
                runner.log(f"{prefix}{identity}，{counter}，「{normalized(button.text)}」{control}")
            else:
                runner.log(f"{prefix}{identity}，{counter}，未识别到单次扫荡按钮")
            if remaining == 0:
                close_detail(ui, screen)
                return {"status": "already_complete"}
            if (boss_name is not None and boss_name == previous_boss) or not daily_verified:
                close_detail(ui, screen)
                return {"status": "unavailable", "reason": "已有一篇完成高难首领扫荡，另一篇的独立剩余次数无法核实"}
            if button is None:
                close_detail(ui, screen)
                return {"status": "unavailable", "reason": "高难首领详情未识别到单次扫荡按钮"}
            if not screen.blue_button(button):
                close_detail(ui, screen)
                return {"status": "unavailable", "reason": "高难首领扫荡按钮当前不可用"}
            ticket_label = high_confidence(screen, TICKET_LABEL, TICKET_ROW)
            if ticket_label is None:
                ticket_label = high_confidence(ui.read_region(screen, TICKET_ROW, classify=False), TICKET_LABEL, TICKET_ROW)
            if ticket_label is None:
                raise EventUIError("未核实首领挑战券余额行")
            before, after, tickets, sweep_after = sweep_preview(ui, screen, ticket_label)
            if (before is not None and before < BOSS_TICKET_COST) or tickets == 0:
                close_detail(ui, screen)
                return {"status": "unavailable", "reason": "现有首领挑战券或扫荡券不足"}
            if before is None or after is None or tickets is None or before - after != BOSS_TICKET_COST:
                raise EventUIError("无法核对高难首领一次扫荡所需的 30 张挑战券及扫荡券余额")
            observed_spend = sweep_after is not None and tickets - sweep_after == 1
            if (sweep_after is not None or different_boss or normalized(button.text).startswith("击破")) and not observed_spend:
                raise EventUIError("无法确认高难首领一次扫荡消耗 1 张扫荡券")
            ui.save("vh_sweep_plan", screen)
            sweep_cost = "扫荡券消耗 1 张" if observed_spend else f"扫荡券余额 {tickets} 张"
            runner.log(f"{prefix}预计消耗首领挑战券 {BOSS_TICKET_COST} 张，{sweep_cost}，点击「{normalized(button.text)}」打开确认")
            ui.click(button)
            preview = ui.wait(confirmation, "核对高难首领扫荡确认", timeout=12)
            confirm = high_confidence(preview, r"确认|确定|OK", (495, 314, 708, 436))
            cancel = high_confidence(preview, r"取消", (260, 314, 477, 436))
            if not cancel or not confirm or not preview.blue_button(confirm):
                raise EventUIError("扫荡确认按钮未核实，未提交扫荡")
            if preview.find(r"宝石|回复次数|恢复次数|购买|(?:扫荡|击败|击破)(?:[2-9]|\d{2,})[次只]|(?:[2-9]|\d{2,})次扫荡",
                            (240, 140, 720, 440)):
                ui.click(cancel)
                raise EventUIError("确认内容超出一次高难扫荡范围，已取消")
            ui.save("vh_sweep_confirmation", preview)
            submitted = True
            ui.click(confirm)
            self.settle(ui)
            report = {"status": "complete", "swept": 1}
            if boss_name is not None:
                report["boss_name"] = boss_name
            return report
        except EventUIError as error:
            ui.save("vh_sweep_blocked")
            report = {"status": "blocked", "reason": str(error)}
            if submitted:
                report["pending_unreconciled"] = f"高难首领扫荡已提交，回执未核实：{error}"
            return report
