"""Sweep unlocked Very Hard bosses in the current revival map."""

from __future__ import annotations

from pcrscript.game_ui.event_layout import event_layout, legacy_hub
from pcrscript.game_ui.screen import EventUIError, normalized
from pcrscript.tasks import BaseTask

from core.pcr_revival_sweep import MapHardSweep, enter_active_revival


VH = r"高难(?:度)?|非常困难|(?i:VERYHARD)"
SWEEP_ONE = r"(?:击败|讨伐|扫荡)[1一](?:只|次)|使用[1一]张(?:扫荡券)?"
SWEEP_CONFIRMATION = r"扫荡券确认|扫荡确认"
SWEEP_RESULT = r"扫荡结果|扫荡券使用结果|扫荡完成"
# The legacy CN client spends 30 boss tickets for one Very Hard sweep.
BOSS_TICKET_COST = 30
VH_BADGE = (170, 22, 425, 72)
BOSS_PANE = (675, 135, 940, 307)
MAP_BOSS_LABELS = (0, 120, 960, 380)
TICKET_BEFORE = (831, 412, 875, 439)
TICKET_AFTER = (884, 412, 928, 439)
SWEEP_TICKETS = (795, 318, 855, 345)
TICKET_LABEL = r"首领挑战券(?:数量|持有数)?|(?i:BOSS)券(?:数量|持有数)?"
TICKET_ROW = (580, 393, 815, 459)
DAILY_COUNTER = (600, 15, 950, 494)
DAILY_COUNTER_CROPS = ((596, 380, 950, 442), (619, 18, 950, 113))
SWEEP_CONTROL = (672, 320, 875, 415)
SWEEP_CONTROL_CROP = (698, 343, 850, 400)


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


def ticket_balance_regions(screen, y):
    left, right = (TICKET_BEFORE[0], TICKET_BEFORE[2]), (TICKET_AFTER[0], TICKET_AFTER[2])
    image = getattr(screen, "image", None)
    if image is not None:
        # The orange arrow moves with the layout. Split at its edges so neither
        # crop cuts off a digit or includes text from the other balance.
        x = 845
        blue, green, red = image[y - 10:y + 11, x:920].astype("int16").transpose(2, 0, 1)
        orange = (red >= 190) & (green >= 70) & (green <= 207) & (red - green >= 40) & (green - blue >= 28)
        columns = (orange.sum(axis=0) >= 2).nonzero()[0]
        if 3 <= len(columns) <= 18 and columns[-1] - columns[0] < 18:
            left = (800, x + int(columns[0]) - 2)
            right = (x + int(columns[-1]) + 2, 950)
    return ((left[0], y - 13, left[1], y + 14), (right[0], y - 13, right[1], y + 14))


def sweep_preview(ui, screen, ticket_label=None):
    """Verify ticket counts for a single submission from the legacy boss panel."""
    # The full-frame recognizer can merge balances on both sides of the arrow
    # into a single high-confidence string such as 5525 for 55 → 25.
    before, after = ticket_balance_regions(screen, ticket_label.center[1]) if ticket_label else (TICKET_BEFORE, TICKET_AFTER)
    return tuple(ui.number(ui.read_region(screen, region, classify=False), region)
                 for region in (before, after, SWEEP_TICKETS))


def confirmation(screen):
    return high_confidence(screen, SWEEP_CONFIRMATION, (275, 104, 690, 207))


def result(screen):
    return high_confidence(screen, SWEEP_RESULT, (265, 14, 700, 155))


def boss_detail(screen):
    return high_confidence(screen, r"(?:BOSS|首领)详情", (15, 10, 310, 80))


def result_button(screen):
    return high_confidence(screen, r"全部跳过|跳过完毕|跳过|确认|确定|关闭|下一步|OK", (375, 400, 945, 530))


def revival_page(screen):
    return not (boss_detail(screen) or confirmation(screen) or result(screen)) and event_layout(screen) == "map"


def close_detail(ui, screen):
    cancel = high_confidence(screen, "取消", (550, 425, 775, 510))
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
        if name := high_confidence(screen, VH, MAP_BOSS_LABELS):
            x, y = name.center
            appearance = high_confidence(
                screen, r"第[1-9]\d*只出现[!！]?", (max(0, x - 65), y - 85, min(960, x + 65), y - 25),
            )
            # The appearance ribbon can cover the usual point above the difficulty badge.
            ui.click((x, appearance.center[1] - 55 if appearance else y - 60))
            return self.wait_detail(ui)
        if not scanned_hub:
            return self.open_from_hub(ui, hard.map.hub())
        return None

    @staticmethod
    def wait_detail(ui):
        screen = ui.wait(boss_detail, "打开复刻高难首领详情", timeout=12)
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
        # Result animation controls only apply while its title remains on
        # screen. Never tap the underlying boss panel a second time.
        for _ in range(3):
            if not result(screen):
                break
            screen = ui.wait(lambda frame: not result(frame) or result_button(frame), "识别高难扫荡回执按钮", timeout=8)
            if result(screen):
                ui.click(result_button(screen))
                screen = ui.capture()
        screen = ui.wait(lambda frame: revival_page(frame) or (not result(frame) and boss_detail(frame)),
                         "收起高难扫荡回执", timeout=10)
        if boss_detail(screen):
            close_detail(ui, screen)

    def run(self):
        self.report_progress("进入当前复刻活动")
        runner = enter_active_revival(self.robot)
        if runner is None:
            return {"status": "unavailable", "reason": "当前没有可进入的复刻活动"}

        from core.pcr_revival_sweep import run_in_revival_parts

        def sweep_part(_part, previous):
            return self.sweep_current_part(
                runner, require_daily_counter=any(report.get("swept") for report in previous.values()),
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

    def sweep_current_part(self, runner, *, require_daily_counter=False):
        ui = runner.ui
        if runner.layout != "map":
            return {"status": "unavailable", "reason": "当前活动不是带首领挑战券的旧版复刻地图"}

        self.report_progress("核对高难首领扫荡条件")
        submitted = False
        try:
            screen = self.open_vh(runner)
            if screen is None:
                return {"status": "unavailable", "reason": "当前复刻页面未发现高难首领"}
            for attempt in range(2):
                remaining = remaining_today(screen, ui)
                if remaining == 0:
                    break
                button = sweep_button(ui, screen, remaining)
                if (button is not None and screen.blue_button(button)
                        and (not require_daily_counter or remaining == 1)):
                    break
                if attempt == 0:
                    screen = self.wait_detail(ui)
            if remaining == 0:
                close_detail(ui, screen)
                return {"status": "already_complete"}
            if require_daily_counter and remaining != 1:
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
            before, after, tickets = sweep_preview(ui, screen, ticket_label)
            if (before is not None and before < BOSS_TICKET_COST) or tickets == 0:
                close_detail(ui, screen)
                return {"status": "unavailable", "reason": "现有首领挑战券或扫荡券不足"}
            if before is None or after is None or tickets is None or before - after != BOSS_TICKET_COST:
                raise EventUIError("无法核对高难首领一次扫荡所需的 30 张挑战券及扫荡券余额")
            ui.save("vh_sweep_plan", screen)
            ui.click(button)
            preview = ui.wait(confirmation, "核对高难首领扫荡确认", timeout=12)
            confirm = high_confidence(preview, r"确认|确定|OK", (495, 314, 708, 436))
            cancel = high_confidence(preview, r"取消", (260, 314, 477, 436))
            if not cancel or not confirm or not preview.blue_button(confirm):
                raise EventUIError("扫荡确认按钮未核实，未提交扫荡")
            if preview.find(r"宝石|回复次数|恢复次数|购买|(?:扫荡|击败)(?:[2-9]|\d{2,})[次只]|(?:[2-9]|\d{2,})次扫荡",
                            (240, 140, 720, 440)):
                ui.click(cancel)
                raise EventUIError("确认内容超出一次高难扫荡范围，已取消")
            ui.save("vh_sweep_confirmation", preview)
            submitted = True
            ui.click(confirm)
            self.settle(ui)
            return {"status": "complete", "swept": 1}
        except EventUIError as error:
            ui.save("vh_sweep_blocked")
            report = {"status": "blocked", "reason": str(error)}
            if submitted:
                report["pending_unreconciled"] = f"高难首领扫荡已提交，回执未核实：{error}"
            return report
