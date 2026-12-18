"""Sweep already cleared hard stages in the currently open revival."""

from __future__ import annotations

import re

from pcrscript.game_ui.abyss_subjugation import sweep_cost
from pcrscript.game_ui.event_layout import event_layout
from pcrscript.game_ui.screen import EventUIError, normalized
from pcrscript.run_session import clock as time
from pcrscript.tasks import BaseTask
from pcrscript.tasks.event_sweep import HardSweep
from pcrscript.tasks.revival_map import RevivalMap
from pcrscript.tasks.task_home import ToHomePage
from pcrscript.tasks.task_revival_event import RevivalEventOnce
from pcrscript.templates import ImageTemplate

from core.pcr_revival_results import RESULT_BUTTONS, sweep_result, sweep_result_button


MAP_LABELS = (0, 135, 960, 465)
MAP_STAGE = r"1-[1-5]"
# These controls only appear in the opened legacy quest detail.
PREVIOUS_STAGE = (25, 275)
NEXT_STAGE = (940, 275)
DETAIL_TITLE = (40, 23, 560, 81)
DETAIL_CANCEL = (550, 420, 755, 525)
ATTEMPTS = (850, 388, 945, 445)
TICKETS = (830, 263, 925, 304)
STAMINA_BEFORE = (635, 387, 699, 444)
STAMINA_AFTER = (707, 387, 767, 444)
SWEEP_BUTTON = (675, 311, 828, 390)
CONFIRM_TITLE = (270, 106, 690, 183)
CONFIRM_BODY = (230, 180, 730, 328)
CONFIRM_COST_LABELS = (240, 230, 410, 340)
CONFIRM_BUTTON = (480, 334, 730, 407)
UNSAFE_PROMPT = r"购买体力|体力回[复復]|体力恢复|恢复挑战次数|剩余挑战次数恢复|消耗宝石|扫荡券不足"
LOCKED_SWEEP = r"未达(?:成|到)\s*3星|(?:3|三)星(?:评价)?通关后|(?:3|三)星(?:评价)?通关才|(?:3|三)星(?:评价)?通关可"
LOCKED_STAGE = r"关卡尚未解锁|关卡未解锁|关卡尚未开放|通关(?:前|上一)(?:一?个)?关卡后"
HARD_MAP_STAGES = frozenset(f"1-{number}" for number in range(1, 6))
MAX_HARD_STAMINA = 20
BULK_ENTRANCE = (875, 110, 955, 177)
BULK_ENTRANCE_LABEL = (886, 137, 950, 169)
BULK_TITLE = (265, 0, 705, 80)
BULK_CANCEL = (435, 440, 715, 529)
BULK_ACTION = (695, 440, 930, 529)
BULK_CLEAR = (730, 75, 935, 142)
BULK_LIST = "关卡一览"
# Full-frame OCR can drop the leading horizontal stroke of 一键.
BULK_PREVIEW = r"(?:一?键)?扫荡确认"
BULK_PREVIEW_LABEL = (390, 26, 570, 59)
BULK_PREVIEW_BOTTOM = 337
BULK_VIEW_BOTTOM = 378
BULK_QUANTITY = (795, 400, 831, 429)
BULK_ACTION_LABEL = (715, 459, 900, 499)
BULK_HARD_ROW = r"(?:[\u3400-\u9fff]{0,24}H(?:ARD)?-?(?:1-)?|困难(?:关卡)?1-)([1-5])"
BULK_NAMED_ROW = r"[\u3400-\u9fff]{1,24}1-([1-5])"
BULK_STAGE_ROW = r"[\u3400-\u9fff]{0,24}(?:(?:N(?:ORMAL)?|V?H(?:ARD)?)-?\d+(?:[-–—]\d+)?|\d+[-–—]\d+)"
BULK_ATTEMPTS = r"(?:剩余挑战次数[:：]?)?([0-3])/3"
BULK_HARD_BADGE = r"(?i:HARD)|困难"
BULK_CLEAR_OPTIONS = r"解除(?:所有|全部)勾选|取消(?:所有|全部)勾选|取消全选"


def enter_active_revival(robot):
    """Reuse upstream navigation without touching its once-per-event state."""
    news = getattr(robot, "_event_news", None)
    if news is None:
        from pcrscript.news import fetch_event_news

        news = fetch_event_news()
    event = news.revival
    if event is None or not event.startTimestamp <= time.time() < event.endTimestamp:
        return None
    options = {"collect_house_stamina": False}
    if output := getattr(robot, "_task_output", None):
        options["output"] = str(output)
    runner = RevivalEventOnce(robot, options=options)
    runner.event = event
    runner.report.update(event=event.name, event_id=event.extras["event_id"])
    runner.enter()
    return runner


VERIFIED_STATUSES = frozenset({"complete", "already_complete", "unavailable"})


def run_in_revival_parts(runner, action):
    """Run on the visible part first, then switch once and recheck the other part."""
    from core.pcr_revival_parts import current_part, switch_part

    screen = runner.ui.last if runner.ui.last is not None else runner.ui.capture()
    first = current_part(screen, runner.ui)
    if first is None:
        return {"当前活动": action("当前活动", {})}
    second = "后篇" if first == "前篇" else "前篇"
    runner.log(f"识别到分篇复刻，先处理{first}")
    reports = {first: action(first, {})}
    if reports[first]["status"] in VERIFIED_STATUSES:
        runner.check_deadline()
        switch_part(runner, runner.ui.capture(), second)
        runner.log(f"已切换至复刻{second}")
        reports[second] = action(second, reports.copy())
    return reports


def summarize_revival_parts(parts):
    statuses = {report["status"] for report in parts.values()}
    reasons = [f"{part}：{reason}" for part, report in parts.items()
               if report["status"] not in VERIFIED_STATUSES
               for reason in (report.get("pending") or [report.get("reason")]) if reason]
    if statuses - VERIFIED_STATUSES:
        status = "partial"
    elif "complete" in statuses:
        status = "complete"
    elif "already_complete" in statuses:
        status = "already_complete"
    else:
        status = "unavailable"
    result = {"status": status, "parts": parts, "pending": reasons}
    unresolved = [f"{part}：{report['pending_unreconciled']}" for part, report in parts.items()
                  if report.get("pending_unreconciled")]
    if unresolved:
        result["pending_unreconciled"] = " / ".join(unresolved)
    return result


def stage_title(screen, name):
    return screen.find(rf"[\u3400-\u9fff]{{0,24}}{re.escape(name)}(?:[^\d-].*)?", DETAIL_TITLE, exact=True)


def map_stage_label(ui, screen, name, *, enlarged=None):
    pattern = re.escape(name)
    if label := screen.find(pattern, MAP_LABELS, exact=True):
        return label
    if enlarged is None:
        enlarged = ui.read_region(screen, MAP_LABELS, classify=False)
    if label := enlarged.find(pattern, MAP_LABELS, exact=True):
        return label
    # The attempts badge remains legible even when the white outlined stage
    # number merges with the map. Read just the number below and left of it.
    badges = []
    for badge in screen.all(r"^[0-3]/3$", MAP_LABELS) + enlarged.all(r"^[0-3]/3$", MAP_LABELS):
        x, y = badge.center
        if any(abs(x - seen_x) <= 4 and abs(y - seen_y) <= 4 for seen_x, seen_y in badges):
            continue
        badges.append((x, y))
        for left, top, right, bottom in ((75, 48, 32, 78), (82, 44, 22, 79)):
            roi = (max(0, x - left), y + top, x - right, min(y + bottom, 468))
            if roi[0] >= roi[2] or roi[1] >= roi[3]:
                continue
            label = ui.read_region(screen, roi, classify=False).find(pattern, roi, exact=True)
            if label and label.score >= .90:
                return label
    return None


def nearby_stage(screen, enlarged, name):
    wanted = int(name[-1])
    candidates = []
    for view in (screen, enlarged):
        for item in view.all(rf"^{MAP_STAGE}$", MAP_LABELS):
            seen = normalized(item.text)
            if seen != name and item.score >= .90:
                candidates.append(item)
    return min(candidates, key=lambda item: (abs(int(normalized(item.text)[-1]) - wanted), -item.score),
               default=None)


def sweep_count(screen):
    button = screen.find(r"(?:使用|消耗)[1-3]张(?:扫荡券)?", SWEEP_BUTTON, exact=True)
    if button and screen.blue_button(button):
        return button, int(re.search(r"[1-3]", normalized(button.text))[0])
    return None, None


def bulk_receipt(screen):
    return sweep_result(screen) or screen.find("获得道具", BULK_TITLE, exact=True)


def bulk_stage_text(item):
    return normalized(item.text).replace("–", "-").replace("—", "-").upper()


def bulk_stage_rows(screen, *, confirmation=False):
    region = (35, 90, 470, 355) if confirmation else (35, 120, 470, BULK_VIEW_BOTTOM)
    return sorted(screen.all(rf"^(?i:{BULK_STAGE_ROW})$", region), key=lambda item: item.center[1])


def bulk_preview_rows(screen, aliases, *, allow_partial=False):
    rows = {}
    visible = bulk_stage_rows(screen, confirmation=True)
    for index, item in enumerate(visible):
        label = bulk_stage_text(item)
        match = re.fullmatch(BULK_HARD_ROW, label)
        if match:
            stage = f"1-{match[1]}"
        else:
            y = item.center[1]
            next_row = visible[index + 1].center[1] if index + 1 < len(visible) else 382
            region = (110, y + 8, 725, min(y + 46, next_row - 6))
            if screen.find(r"(?i:NORMAL)|普通", region, exact=True):
                return None
            if not screen.find(BULK_HARD_BADGE + r"|剩余挑战次数(?:[:：]?[0-3]/3)?", region, exact=True):
                if allow_partial and label in aliases and y + 34 > BULK_PREVIEW_BOTTOM:
                    continue
                return None
            stage = aliases.get(label)
        if stage is None or stage in rows:
            return None
        rows[stage] = item
    return rows


class MapHardSweep:
    def __init__(self, runner):
        self.runner = runner
        self.map = RevivalMap(runner)
        self.ui = runner.ui
        self.hard_selected = ImageTemplate("btn_hard_selected", threshold=.90, roi=(810, 45, 960, 115))

    def on_hard_tab(self, screen):
        if self.hard_selected.match(screen.image):
            return True
        label = screen.find("困难", (810, 50, 960, 115), exact=True)
        if label is None or label.score < .90:
            return False
        x, y = label.center
        # The selected legacy tab has a red fill and the unselected one is white.
        patch = screen.image[y-10:y+11, max(0, x-27):x+28].astype("int16")
        blue, green, red = patch.transpose(2, 0, 1)
        return bool(((red > 155) & (red - green > 50) & (red - blue > 45)).mean() > .28)

    def open_hard(self):
        screen = self.map.home()
        if not self.on_hard_tab(screen):
            self.ui.expect_click("困难", (810, 50, 960, 115), exact=True)
        return self.ui.wait(
            lambda frame: self.on_hard_tab(frame)
            and frame.find("讨伐证交换", (700, 360, 960, 480)),
            "确认复刻困难地图",
            timeout=12,
        )

    def bulk_list(self, *, on_overlay=None):
        def ready(frame):
            return (frame.find(BULK_LIST, BULK_TITLE, exact=True)
                    and not bulk_receipt(frame)
                    and not frame.find(UNSAFE_PROMPT, (180, 80, 800, 460))
                    and not frame.find("正在.*连接|加载中|下载中")
                    and (on_overlay is not None or not frame.find("未勾选任何关卡")))

        return self.ui.wait(ready, "复刻困难扫荡列表", timeout=12, handle=on_overlay)

    def click_bulk_entry(self, screen, *, offset=11):
        button = screen.find("扫荡", BULK_ENTRANCE, exact=True)
        for roi in (BULK_ENTRANCE_LABEL, BULK_ENTRANCE):
            if button is not None:
                break
            button = self.ui.read_region(screen, roi, classify=False).find("扫荡", roi, exact=True)
        if button is None:
            return False
        x, y = button.center
        self.ui.click((x, y - offset))
        return True

    def bulk_fallback(self, reason, *, screen=None):
        if screen is not None:
            self.ui.save("revival_bulk_fallback", screen)
        self.runner.log(f"复刻批量扫荡：{reason}，改为逐关扫荡")

    def leave_bulk(self, reason=None):
        if reason:
            self.bulk_fallback(reason, screen=self.ui.last)
        self.ui.expect_click("取消", BULK_CANCEL, exact=True)
        self.open_hard()

    def bulk_remaining(self, screen, row, bottom, *, named):
        y = row.center[1]
        if bottom <= y:
            return None
        region = (408, y - 4, 505, bottom)
        hard_badge = screen.find(BULK_HARD_BADGE, (110, y + 8, 390, bottom), exact=True) if named else None
        if named and hard_badge is None:
            # An old map uses the same 1-1 labels in both difficulties. Only
            # accept a named row when the list itself identifies a daily limit.
            region = (215, y - 5, 725, bottom)
            counter = screen.find(r"剩余挑战次数[:：]?([0-3])/3", region, exact=True)
            if counter:
                return int(re.search(r"([0-3])/3$", normalized(counter.text))[1])
            label = screen.find("剩余挑战次数", region, exact=True)
            if label is None:
                return None
            x, marker_y = label.center
            region = (max(x - 18, 215), max(y - 5, marker_y - 12), min(x + 185, 745), min(bottom, marker_y + 21))
        counter = screen.find(BULK_ATTEMPTS, region, exact=True)
        if counter is None:
            counter = self.ui.read_region(screen, region, classify=False).find(BULK_ATTEMPTS, region, exact=True)
        return int(re.fullmatch(BULK_ATTEMPTS, normalized(counter.text))[1]) if counter else None

    def bulk_counts(self, screen, wanted=HARD_MAP_STAGES, *, selection=None, on_overlay=None):
        # The selector remembers its scroll position. Scan overlapping frames
        # and reverse direction when an endpoint stops moving.
        observed = {}
        for direction in (-1, 1):
            previous = None
            for _ in range(5):
                self.runner.check_deadline()
                rows = bulk_stage_rows(screen)
                signature = tuple((bulk_stage_text(row), row.center) for row in rows)
                if signature == previous:
                    break
                previous = signature
                visible = {}
                for index, row in enumerate(rows):
                    label = bulk_stage_text(row)
                    hard = re.fullmatch(BULK_HARD_ROW, label)
                    named = re.fullmatch(BULK_NAMED_ROW, label) if not label.startswith("普通") else None
                    match = hard or named
                    if match is None:
                        continue
                    stage = f"1-{match[1]}"
                    if stage not in wanted:
                        continue
                    y = row.center[1]
                    if y + 34 > BULK_VIEW_BOTTOM:
                        continue  # A row title can be visible while its counter is clipped.
                    next_row = rows[index + 1].center[1] if index + 1 < len(rows) else BULK_VIEW_BOTTOM + 6
                    bottom = min(y + 48, BULK_VIEW_BOTTOM, next_row - 6)
                    count = self.bulk_remaining(screen, row, bottom, named=hard is None)
                    if count is None:
                        continue
                    values = (label, count)
                    if stage in visible or (stage in observed and observed[stage] != values):
                        return {}
                    if selection is not None and selection.get(stage) != values:
                        return {}
                    visible[stage] = (values, y)
                for stage, (values, y) in visible.items():
                    if selection is not None and stage not in observed:
                        self.ui.click((851, y + 16), delay=.2)
                    observed[stage] = values
                if wanted == observed.keys():
                    return observed
                # Scroll by less than the viewport height minus one complete row.
                first, last = (345, 220) if direction < 0 else (220, 345)
                self.ui.swipe((700, first), (700, last))
                screen = self.bulk_list(on_overlay=on_overlay)
        return observed

    def open_bulk_from_hard(self):
        screen = self.open_hard()
        for offset in (11, 21):
            if not self.click_bulk_entry(screen, offset=offset):
                return self.bulk_fallback("未识别到地图右上角扫荡入口", screen=screen)
            try:
                return self.bulk_list()
            except EventUIError:
                screen = self.ui.capture()
                if screen.find(BULK_LIST, BULK_TITLE, exact=True):
                    return self.leave_bulk("无法确认复刻批量列表已稳定")
                if event_layout(screen) != "map" or not self.on_hard_tab(screen):
                    self.runner.log("复刻批量扫荡：点击入口后未能核实当前画面")
                    raise
        return self.bulk_fallback("两次点击入口后仍停在困难地图", screen=screen)

    def bulk_footer_cost(self, screen):
        costs = []
        for name, region in (("体力", (45, 385, 155, 416)), ("券|扫荡券", (45, 416, 155, 444))):
            label = screen.find(name, region, exact=True)
            if label is None:
                costs.append(None)
                continue
            y = label.center[1]
            before = self.ui.number(screen, (250, y - 12, 328, y + 12))
            after = self.ui.number(screen, (370, y - 12, 438, y + 12))
            costs.append(before - after if before is not None and after is not None else None)
        return tuple(costs)

    def bulk_preview_visible(self, frame):
        if frame.find(BULK_PREVIEW, BULK_TITLE, exact=True):
            return True
        title = self.ui.read_region(frame, BULK_PREVIEW_LABEL, classify=False)
        return bool(title.find(BULK_PREVIEW, BULK_PREVIEW_LABEL, exact=True))

    def bulk_confirmation_counts(self, frame, plan, aliases, *, can_scroll):
        actual = {}
        previous = None
        for _ in range(5 if can_scroll else 1):
            rows = bulk_preview_rows(frame, aliases, allow_partial=can_scroll)
            if rows is None or rows.keys() - plan.keys():
                return frame, None
            signature = tuple((stage, row.center) for stage, row in rows.items())
            if signature == previous:
                break
            previous = signature
            for stage, row in rows.items():
                y = row.center[1]
                # The fixed footer covers the last row and contains other numbers.
                if y + 30 > BULK_PREVIEW_BOTTOM:
                    continue
                count = self.ui.number(frame, (830, y + 3, 925, min(y + 48, BULK_PREVIEW_BOTTOM)))
                if count is not None:
                    if count != plan[stage]:
                        return frame, None
                    actual[stage] = count
            if actual == plan or not can_scroll:
                break
            self.runner.check_deadline()
            self.ui.swipe((700, 308), (700, 200))
            frame = self.ui.wait(self.bulk_preview_visible,
                                 "复刻批量扫荡确认列表", timeout=6)
        return frame, actual

    def try_bulk(self):
        screen = self.open_bulk_from_hard()
        if screen is None:
            return None
        self.ui.save("revival_bulk_selector", screen)
        remaining = self.bulk_counts(screen)
        if not remaining:
            return self.leave_bulk("列表未核实到困难关卡的剩余次数")
        selection = {stage: (label, count) for stage, (label, count) in remaining.items() if count}
        plan = {stage: count for stage, (_, count) in selection.items()}
        if not plan:
            self.leave_bulk()
            return dict.fromkeys(remaining, 0)
        total_sweeps = sum(plan.values())
        self.runner.log(f"复刻批量扫荡：已核实 {len(plan)} 个困难关卡，计划 {total_sweeps} 次")

        screen = self.bulk_list()
        clear = screen.find(BULK_CLEAR_OPTIONS, BULK_CLEAR, exact=True)
        if clear:
            self.ui.click(clear)
            screen = self.bulk_list()
        elif not screen.find("全部勾选|勾选全部|全选", BULK_CLEAR, exact=True):
            return self.leave_bulk("无法确认复刻批量扫荡勾选状态")
        selected = self.bulk_counts(screen, plan.keys(), selection=selection)

        target = max(plan.values())
        for _ in range(4):
            screen = self.bulk_list()
            current = self.ui.number(screen, BULK_QUANTITY)
            if current is None:
                current = self.ui.number(screen, (775, 395, 840, 436))
            if current == target:
                break
            if current is None or not 1 <= current <= 9:
                return self.leave_bulk("无法确认复刻批量扫荡次数")
            for _ in range(abs(current - target)):
                self.ui.click((885 if current < target else 733, 413), delay=.1)
        else:
            return self.leave_bulk("复刻批量扫荡次数设置未生效")
        stamina_cost, sweep_tickets = self.bulk_footer_cost(screen)
        valid_stamina = stamina_cost is not None and 0 < stamina_cost <= MAX_HARD_STAMINA * total_sweeps
        if sweep_tickets is not None and sweep_tickets != total_sweeps:
            return self.leave_bulk(f"批量列表预计消耗 {sweep_tickets} 张扫荡券，计划为 {total_sweeps} 张")
        if stamina_cost is not None and not valid_stamina:
            return self.leave_bulk(f"批量列表体力预览 {stamina_cost} 无法与计划核对")
        if selected != selection and (sweep_tickets != total_sweeps or not valid_stamina):
            return self.leave_bulk(f"勾选后只复核到 {len(selected)}/{len(selection)} 关，且无法核实完整消费预览")

        button = screen.find("一?键扫荡", BULK_ACTION, exact=True)
        if button is None:
            button = self.ui.read_region(screen, BULK_ACTION_LABEL, classify=False).find(
                "一?键扫荡", BULK_ACTION_LABEL, exact=True)
        if not screen.blue_button(button) or screen.find("体力不足|扫荡券不足", (35, 440, 470, 505)):
            return self.leave_bulk("未核实到可点击的一键扫荡按钮或提示资源不足")

        self.runner.log(f"复刻批量扫荡：打开确认页，勾选复核 {len(selected)}/{len(selection)} 关，"
                        f"预计消耗 {sweep_tickets if sweep_tickets is not None else '未读到'} 张扫荡券")
        self.ui.click(button)
        screen = self.ui.wait(self.bulk_preview_visible,
                              "复刻批量扫荡确认", timeout=8)
        aliases = {label: stage for stage, (label, _) in selection.items()}
        screen, actual = self.bulk_confirmation_counts(screen, plan, aliases, can_scroll=sweep_tickets == total_sweeps)
        total_stamina = self.ui.number(screen, (225, 340, 265, 375))
        if screen.find("消耗体力", CONFIRM_COST_LABELS, exact=True):
            total_stamina = sweep_cost(self.ui, screen, "消耗体力") or total_stamina
        confirm = screen.find("挑战|开始扫荡|确认|确定", BULK_CANCEL, exact=True)
        # Some layouts expose the aggregate again under the fixed footer.
        total = None
        if screen.find("合计扫荡次数", (770, 338, 925, 365), exact=True):
            total = self.ui.number(screen, (835, 367, 902, 401))
        if (actual != plan or (total is not None and total != total_sweeps)
                or total_stamina is None or not 0 < total_stamina <= MAX_HARD_STAMINA * total_sweeps
                or (valid_stamina and total_stamina != stamina_cost)
                or not screen.blue_button(confirm)):
            self.ui.save("revival_bulk_preview_unverified", screen)
            self.ui.expect_click("取消", (160, 440, 715, 529), exact=True)
            self.bulk_list()
            return self.leave_bulk(f"确认页核对到 {len(actual or {})}/{len(plan)} 关、体力 {total_stamina}，与扫荡计划不符")

        self.ui.save("revival_bulk_confirm", screen)
        self.ui.click(confirm)
        self.settle_bulk(plan)
        self.runner.log(f"复刻批量扫荡：已核实困难关卡扫荡 {sum(plan.values())} 次")
        return {stage: plan.get(stage, 0) for stage in remaining}

    def settle_bulk(self, plan):
        saw_receipt = False

        def handle_overlay(screen):
            nonlocal saw_receipt
            if screen.find(UNSAFE_PROMPT, (180, 80, 800, 460)):
                self.ui.expect_click("取消|关闭", (200, 300, 800, 525), exact=True)
                raise EventUIError("复刻批量扫荡遇到资源恢复提示")
            if bulk_receipt(screen):
                if not saw_receipt:
                    self.runner.log("复刻批量扫荡：已看到扫荡结果，继续核对剩余次数")
                saw_receipt = True
                self.dismiss_sweep_result(screen)
                return True
            if screen.find("限定商店|限时商店", (200, 115, 800, 320)):
                self.ui.expect_click("取消|关闭", (200, 300, 800, 525), exact=True)
                return True
            return False

        # A stale selector may appear between submission and the result animation.
        # Do not scroll it immediately. A late receipt can also interrupt a page turn.
        stable_lists = 0
        for _ in range(40):
            self.runner.check_deadline()
            screen = self.ui.capture()
            if handle_overlay(screen) or screen.find("正在.*连接|加载中|下载中"):
                stable_lists = 0
                time.sleep(.5)
                continue
            if not screen.find(BULK_LIST, BULK_TITLE, exact=True):
                stable_lists = 0
                if (saw_receipt and event_layout(screen) == "map" and self.on_hard_tab(screen)
                        and self.click_bulk_entry(screen)):
                    screen = self.bulk_list(on_overlay=handle_overlay)
                else:
                    time.sleep(.5)
                    continue
            stable_lists += 1
            if not saw_receipt and stable_lists < 4:
                time.sleep(.5)
                continue
            found = self.bulk_counts(screen, plan.keys(), on_overlay=handle_overlay)
            unresolved = [stage for stage in sorted(plan) if stage not in found or found[stage][1] != 0]
            if not unresolved:
                self.ui.save("revival_bulk_settled", screen)
                self.leave_bulk()
                return
            if saw_receipt:
                # Exhausted rows may be greyed out. Only read their details.
                self.leave_bulk()
                for stage in unresolved:
                    detail = self.stage(stage)
                    if detail is None or self.remaining(detail, stage) != 0:
                        raise EventUIError(f"复刻批量扫荡后未核实困难 {stage} 次数，不再重复扫荡")
                    self.leave_stage(stage)
                return
            time.sleep(.5)
        raise EventUIError("复刻批量扫荡提交后未核实关卡次数，不再重复扫荡")

    def wait_stage_detail(self, name):
        detail = self.ui.wait(
            lambda frame: (
                stage_title(frame, name)
                and (frame.find("剩余挑战次数", (760, 355, 955, 447))
                     or frame.find(LOCKED_SWEEP, (550, 244, 948, 401)))
            ) or frame.find(LOCKED_STAGE, (240, 130, 720, 355)),
            f"确认复刻困难 {name} 详情",
            timeout=12,
        )
        if detail.find(LOCKED_STAGE, (240, 130, 720, 355)):
            close = detail.find("取消|关闭", (250, 330, 710, 482), exact=True)
            if close is None and not detail.find(UNSAFE_PROMPT, (200, 85, 800, 525)):
                close = detail.find("确认|确定|OK", (250, 330, 710, 482), exact=True)
            if close is None:
                raise EventUIError(f"无法关闭复刻困难 {name} 的锁定提示")
            self.ui.click(close)
            return None
        return detail

    def open_map_stage(self, label):
        x, y = label.center
        self.ui.click((x, y - 55))
        return self.wait_stage_detail(normalized(label.text))

    def stage(self, name):
        screen = self.open_hard()
        for shift in (1, -1, -1, 0):
            label = screen.find(re.escape(name), MAP_LABELS, exact=True)
            if label is None:
                enlarged = self.ui.read_region(screen, MAP_LABELS, classify=False)
                label = map_stage_label(self.ui, screen, name, enlarged=enlarged)
            if label:
                detail = self.open_map_stage(label)
                if detail is None:
                    self.skip(name, "关卡尚未开放")
                return detail

            # Small outlined labels may disappear from OCR while a different
            # stage number remains readable. Navigate inside a verified detail.
            neighbor = nearby_stage(screen, enlarged, name)
            if neighbor is None:
                wanted = int(name[-1])
                for candidate in (wanted - 1, wanted + 1):
                    if 1 <= candidate <= 5:
                        neighbor = map_stage_label(self.ui, screen, f"1-{candidate}", enlarged=enlarged)
                        if neighbor is not None:
                            break
            if neighbor and (detail := self.open_map_stage(neighbor)) is not None:
                start = int(normalized(neighbor.text)[-1])
                wanted = int(name[-1])
                direction = 1 if wanted > start else -1
                self.runner.log(f"复刻困难 {name} 地图编号未读到，从 1-{start} 的详情切换")
                for number in range(start + direction, wanted + direction, direction):
                    self.runner.check_deadline()
                    self.ui.click(NEXT_STAGE if direction > 0 else PREVIOUS_STAGE)
                    detail = self.wait_stage_detail(f"1-{number}")
                    if detail is None:
                        self.skip(name, f"切换到 1-{number} 时提示关卡尚未开放")
                        return None
                return detail
            if shift:
                # A prior task or an animation can leave the map shifted.
                start, end = ((230, 258), (730, 258)) if shift > 0 else ((730, 258), (230, 258))
                self.ui.swipe(start, end)
                screen = self.open_hard()
        self.ui.save(f"revival_hard_{name}_map_unverified", screen)
        raise EventUIError(f"复刻困难地图未定位到 {name}")

    def remaining(self, screen, name):
        if not stage_title(screen, name):
            return None
        pattern = r"(?:剩余挑战次数)?([0-3])/3"
        item = screen.find(pattern, ATTEMPTS, exact=True)
        if item is None:
            item = self.ui.read_region(screen, ATTEMPTS).find(pattern, ATTEMPTS, exact=True)
        return int(re.fullmatch(pattern, normalized(item.text))[1]) if item else None

    def read_stamina(self, screen, roi):
        value = self.ui.number(screen, roi)
        if value is None:
            # A recovery timer can spill into the full stamina region above the digits.
            value = self.ui.number(screen, (roi[0], 400, roi[2], 429))
        if value is None and roi == STAMINA_AFTER:
            # OCR can merge 46 → 19 into "4619". Isolate the blue digits
            # between the orange arrow and the remaining-attempts label.
            value = self.ui.number_crop(screen, (712, 401, 752, 425))
        return value

    def sweep_stage(self, screen, name):
        if stage_title(screen, name) and screen.find(LOCKED_SWEEP, (550, 244, 948, 401)):
            return self.skip(name, "未达到扫荡解锁条件")
        remaining = self.remaining(screen, name)
        if remaining is None:
            raise EventUIError(f"无法核对复刻困难 {name} 的剩余次数")
        if remaining == 0:
            return 0
        stock_label = screen.find(r"(?:\d+|\d{1,3}(?:,\d{3})+)张?", TICKETS, exact=True)
        stock = int(normalized(stock_label.text).replace(",", "").removesuffix("张")) if stock_label else self.ui.number(screen, TICKETS)
        stamina = self.read_stamina(screen, STAMINA_BEFORE)
        if stock is None or stamina is None:
            raise EventUIError(f"无法读取复刻困难 {name} 的体力或扫荡券")
        if stock == 0 or stamina == 0 or screen.find("体力不足|扫荡券不足", (550, 244, 948, 440)):
            return self.skip(name, "现有体力或扫荡券不足")
        button, current = sweep_count(screen)
        if button is None:
            raise EventUIError(f"未核实复刻困难 {name} 的可用扫荡按钮")
        after = self.read_stamina(screen, STAMINA_AFTER)
        if after is None:
            raise EventUIError(f"无法读取复刻困难 {name} 的体力预览")
        cost, remainder = divmod(stamina - after, current)
        if remainder or not 0 < cost <= MAX_HARD_STAMINA:
            raise EventUIError(f"复刻困难 {name} 的体力预览与扫荡次数不符")
        target = min(remaining, stock, stamina // cost)
        if not target:
            return self.skip(name, "现有体力或扫荡券不足")
        for _ in range(4):
            if current == target:
                break
            self.ui.click((878 if current < target else 626, button.center[1]), delay=.4)
            screen = self.ui.capture()
            button, current = sweep_count(screen)
            if button is None or self.remaining(screen, name) != remaining:
                raise EventUIError(f"调整复刻困难 {name} 的扫荡次数后界面发生变化")
        else:
            raise EventUIError(f"无法调整复刻困难 {name} 的扫荡次数")
        before = self.read_stamina(screen, STAMINA_BEFORE)
        after = self.read_stamina(screen, STAMINA_AFTER)
        if before is None or after is None or before - after != target * cost:
            raise EventUIError(f"复刻困难 {name} 的体力预览与扫荡次数不符")
        self.ui.save(f"revival_hard_{name}_plan", screen)
        self.ui.click(button)
        self.settle(name, remaining - target, target, target * cost)
        if target < remaining:
            self.skip(name, f"现有体力或扫荡券不足，剩余 {remaining - target} 次")
        return target

    def skip(self, name, reason):
        self.runner.report.setdefault("sweep_skipped", {})[name] = reason
        self.runner.log(f"跳过复刻困难 {name}：{reason}")
        return 0

    def dismiss_sweep_result(self, screen):
        button = sweep_result_button(screen)
        if button is None:
            button = sweep_result_button(self.ui.read_region(screen, RESULT_BUTTONS, classify=False))
        if button is not None:
            self.ui.click(button)

    def leave_stage(self, name):
        def ready(screen):
            return (not sweep_result(screen) and stage_title(screen, name)
                    and screen.find("取消", DETAIL_CANCEL, exact=True))

        def handle(screen):
            if sweep_result(screen):
                self.dismiss_sweep_result(screen)

        screen = self.ui.wait(ready, f"返回复刻困难 {name} 详情后关闭", timeout=12, handle=handle)
        self.ui.click(screen.find("取消", DETAIL_CANCEL, exact=True))

    def settle(self, name, expected_remaining, tickets, stamina):
        submitted = False
        saw_receipt = False
        for _ in range(40):
            self.runner.check_deadline()
            screen = self.ui.capture()
            if screen.find(UNSAFE_PROMPT, (200, 85, 800, 525)):
                cancel = screen.find("取消|关闭", (200, 300, 800, 520), exact=True)
                if cancel:
                    self.ui.click(cancel)
                raise EventUIError("扫荡遇到资源或次数恢复提示，停止消费")
            if screen.find("扫荡券?确认", CONFIRM_TITLE, exact=True):
                if not submitted:
                    if screen.find(r"消耗体力|消耗(?:扫荡)?券", CONFIRM_COST_LABELS, exact=True):
                        actual_tickets = sweep_cost(self.ui, screen, "消耗券")
                        actual_stamina = sweep_cost(self.ui, screen, "消耗体力")
                        if (actual_tickets, actual_stamina) != (tickets, stamina):
                            self.ui.save(f"revival_hard_{name}_confirm_mismatch", screen)
                            raise EventUIError(
                                f"复刻困难 {name} 扫荡确认与计划不符（扫荡券 {actual_tickets}／{tickets}，"
                                f"体力 {actual_stamina}／{stamina}，前者为识别结果，None 表示未读到）"
                            )
                    else:
                        prompt = normalized(screen.text(CONFIRM_BODY))
                        if not all(word in prompt for word in ("扫荡券", "体力", "关卡")):
                            self.ui.save(f"revival_hard_{name}_confirm_unrecognized", screen)
                            raise EventUIError(f"复刻困难 {name} 的扫荡确认内容无法核实")
                    button = screen.find("确认|确定|OK", CONFIRM_BUTTON, exact=True)
                    if button and screen.blue_button(button):
                        self.ui.save(f"revival_hard_{name}_confirm", screen)
                        self.ui.click(button)
                        submitted = True
            elif submitted and sweep_result(screen):
                saw_receipt = True
                self.dismiss_sweep_result(screen)
            elif submitted and screen.find("限定商店|限时商店", (200, 115, 800, 320)):
                self.ui.expect_click("取消|关闭", (200, 300, 800, 525), exact=True)
            elif submitted and not screen.find("正在.*连接|加载中|下载中"):
                if saw_receipt and event_layout(screen) == "map" and not stage_title(screen, name):
                    screen = self.stage(name)
                    if screen is None:
                        raise EventUIError(f"无法返回复刻困难 {name} 核对扫荡结果")
                if (screen.find("取消", DETAIL_CANCEL, exact=True)
                        and self.remaining(screen, name) == expected_remaining):
                    self.ui.save(f"revival_hard_{name}_settled", screen)
                    return
            time.sleep(.55)
        raise EventUIError(f"未核实复刻困难 {name} 扫荡后的剩余次数")

    def run(self):
        counts = self.try_bulk() or {}
        self.runner.report["sweep_counts"] = counts
        if counts and counts.keys() != HARD_MAP_STAGES:
            self.runner.log(f"复刻批量扫荡：已核实 {len(counts)}/5 个困难关卡，剩余关卡逐个检查")
        for number in range(1, 6):
            name = f"1-{number}"
            if name in counts:
                continue
            self.runner.report_progress(f"复刻困难 {name}", number - 1, 5)
            screen = self.stage(name)
            if screen is None:
                counts[name] = 0
                continue
            counts[name] = self.sweep_stage(screen, name)
            self.leave_stage(name)
        return any(counts.values())


class SweepRevivalHard(BaseTask):
    def run(self):
        self.report_progress("检查复刻开放时间")
        runner = enter_active_revival(self.robot)
        if runner is None:
            return {"status": "unavailable", "reason": "当前没有开放挑战的复刻活动"}
        if runner.layout == "list":
            self.report_progress("扫荡列表式复刻困难关卡")
            already_complete = HardSweep(runner).run() is True
            pending = runner.report["pending"]
            if pending:
                runner.report["status"] = ("unavailable" if all(
                    "体力不足以完成困难批量扫荡" in reason for reason in pending) else "partial")
            else:
                runner.report["status"] = "already_complete" if already_complete else "complete"
        else:
            parts = run_in_revival_parts(runner, lambda _part, _previous: sweep_map_part(runner))
            runner.report.update(parts.get("当前活动") or summarize_revival_parts(parts))
        if runner.report["status"] in VERIFIED_STATUSES:
            ToHomePage(self.robot).run(timeout=60)
        return runner.report


def sweep_map_part(runner):
    runner.report.pop("sweep_skipped", None)
    swept = MapHardSweep(runner).run()
    counts = runner.report.pop("sweep_counts")
    skips = runner.report.pop("sweep_skipped", {})
    result = {"status": "complete" if swept else "already_complete", "sweep_counts": counts}
    if skips:
        result.update(status="unavailable", sweep_skipped=skips, reason=(
            f"已扫荡 {sum(counts.values())} 次；" + "；".join(f"{name} {why}" for name, why in skips.items())
        ))
    return result
