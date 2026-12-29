"""Find the first battle event, spend existing stamina, and claim its missions."""

import cv2
import numpy as np

from .claims import _bulk_controls, _claim_all, _gold_button
from .common import ADVENTURES_TITLE, BACK_BUTTON, CLAIM_NEXT, REWARD_TAP, WAIT_FOR_POPUP, BattleError, template
from .event_detail import story_detail_balance_regions, story_skip_confirm
from .event_guide import event_guide_button, event_guide_visible
from .event_stages import (
    STORY_COST_ICON, STORY_COSTS, STORY_STAMINA, story_event, story_hard_evidence, story_hard_row, story_hard_tab,
    story_stage_tab,
)
from .numbers import read_number


EVENT_TITLE = (98, 14, 153, 52)
CAROUSEL_DOTS = (745, 578, 282, 40)
CAROUSEL_COVERED_DOT = (912, 582, 34, 15)
BANNER_DATES = ((598, 554, 80, 25), (905, 554, 80, 25))
CAROUSEL_NEXT = (1180, 480, 65, 65)
CAROUSEL_PREVIOUS = (530, 480, 65, 65)
EVENT_TAB = (860, 70, 205, 52)
STAMINA = (435, 21, 115, 24)
STAGE_COSTS = (1124, 121, 102, 555)
DETAIL_TITLE = (550, 26, 184, 47)
DETAIL_COST = (822, 559, 65, 50)
DETAIL_BUTTONS = (535, 615, 425, 66)
DETAIL_CLOSE = (1185, 17, 49, 61)
DETAIL_BALANCES = ((959, 565, 75, 38), (1146, 567, 67, 33))
SKIP_PROMPT = (370, 73, 540, 122)
SKIP_BALANCES = ((595, 342, 79, 34), (763, 342, 81, 34))
SKIP_UNIT_PRICE = (728, 189, 41, 24)
SKIP_COUNT_LINE = (522, 234, 165, 37)
SKIP_CONFIRM = (634, 624, 224, 66)
SKIP_MAX = (843, 224, 93, 88)
MISSION_ENTRY = (10, 304, 103, 69)
MISSION_TITLE = (507, 23, 266, 44)
MISSION_CLOSE = (1100, 24, 66, 46)
MISSION_BULK = (500, 614, 273, 75)
MISSION_REWARDS = (975, 135, 133, 447)
MISSION_TABS = (
    ("event_mission_daily", (192, 92, 103, 37), "每日任务"),
    ("event_mission_limited", (192, 150, 103, 37), "期间限定任务"),
)


class _StageCostUnreadable(BattleError):
    """A visible event row did not yield a verified stamina cost."""


def _positions(ui, name, frame, region, *, axis, threshold=0.90):
    """Find non-overlapping instances along a single row or column."""
    remaining = [region]
    matches = []
    while remaining:
        area = remaining.pop()
        hit = ui.find(name, frame, region=area, threshold=threshold)
        if hit is None:
            continue
        matches.append(hit)
        before = list(area)
        before[axis + 2] = hit[axis] - area[axis]
        after = list(area)
        after[axis] = hit[axis] + hit[axis + 2]
        after[axis + 2] = area[axis] + area[axis + 2] - after[axis]
        remaining.extend(tuple(part) for part in (before, after) if part[axis + 2] > 0)
    return sorted(matches, key=lambda box: box[axis])


def _quest_visible(ui, frame):
    return ui.find_bright("common_adventures", frame, region=ADVENTURES_TITLE)


def _corridor_visible(ui, frame):
    return ui.find_bright("event_header", frame, region=EVENT_TITLE)


def _active_page_x(ui, frame):
    if _quest_visible(ui, frame):
        current = ui.find_bright("event_page_active", frame, region=CAROUSEL_DOTS)
        if current is None:
            # The floating event badge covers the last dot, leaving its shaded upper edge visible.
            current = ui.find("event_page_active_covered", frame, region=CAROUSEL_COVERED_DOT, threshold=.88)
        if current:
            return current[0] + current[2] // 2
    return None


def _idle_pages(ui, frame):
    return [x + width // 2 for x, _, width, _ in
            _positions(ui, "event_page_idle", frame, CAROUSEL_DOTS, axis=0, threshold=.85)]


def _carousel_move(ui, source_x, *, right):
    name, region = ("event_carousel_next", CAROUSEL_NEXT) if right else ("event_carousel_previous", CAROUSEL_PREVIOUS)

    def on_source(frame):
        current_x = _active_page_x(ui, frame)
        return current_x is not None and abs(current_x - source_x) <= 4

    def arrow(frame):
        if on_source(frame):
            return ui.find_bright(name, frame, region=region)
        return None

    def moved(frame):
        current_x = _active_page_x(ui, frame)
        return current_x is not None and abs(current_x - source_x) > 4

    try:
        return ui.navigate(arrow, moved, description="切换活动轮播页", timeout=7,
                           offsets=((0, 0), (0, 8), (0, -8)))
    except BattleError as exc:
        if exc.status != "wrong_scene":
            raise
        frame = ui.read_scene()
        if moved(frame):
            return frame
        if not on_source(frame):
            raise
        if not any((x - source_x) * (1 if right else -1) > 4 for x in _idle_pages(ui, frame)):
            return None
        start, end = (1070, 690) if right else (690, 1070)
        ui.swipe(start, 512, end, 512)
        return ui.navigate(lambda _: None, moved, description="滑动活动轮播页", timeout=5)


def _wait_for_carousel_page(ui):
    return ui.navigate(lambda _: None, lambda frame: _active_page_x(ui, frame),
                       description="当前活动轮播页码", timeout=5)


def _restore_carousel_page(ui, frame, target_x):
    if target_x is None:
        return frame
    if _active_page_x(ui, frame) is None:
        frame = _wait_for_carousel_page(ui)
    for _ in range(10):
        source_x = _active_page_x(ui, frame)
        delta = target_x - source_x
        if abs(delta) <= 4:
            return frame
        frame = _carousel_move(ui, source_x, right=delta > 0)
        if frame is None:
            break
    raise BattleError("无法回到刚检查的活动轮播页", status="wrong_scene")


def _event_back(ui, frame):
    if not _quest_visible(ui, frame) and not event_guide_visible(ui, frame):
        return ui.find_bright("common_back", frame, region=BACK_BUTTON)
    return None


def _dated_banner(ui, frame, region, target_x):
    if target_x is not None:
        current_x = _active_page_x(ui, frame)
        if current_x is None or abs(current_x - target_x) > 4:
            return None
    if ui.find("event_banner_ended", frame, region=(region[0] + 94, 553, 182, 27)):
        return None
    date_label = ui.find("event_banner_period", frame, region=region)
    if date_label:
        return date_label[0] + 35, date_label[1] - 83, 130, 53
    return ui.find("event_banner_mirror", frame, region=(region[0] - 8, 450, 280, 132))


def _open_battle_event(ui):
    ui.adventures()
    frame = ui.read_scene()
    visited = []
    for _ in range(10):
        target_x = _active_page_x(ui, frame)
        if target_x is not None and any(abs(target_x - page) <= 4 for page in visited):
            return None
        for date_region in BANNER_DATES:
            def find_banner(frame):
                if _quest_visible(ui, frame):
                    return _dated_banner(ui, frame, date_region, target_x)
                return None

            button = find_banner(frame)
            if not button:
                continue
            try:
                opened = ui.navigate(find_banner, lambda frame: _event_back(ui, frame), description="活动横幅页面",
                                     offsets=((0, 0), (18, 0), (-18, 0)))
            except BattleError as exc:
                if exc.status != "wrong_scene" or target_x is None:
                    raise
                frame = ui.read_scene()
                if find_banner(frame) != button:
                    raise
                ui.report("活动横幅多次点击未打开，继续检查下一个活动")
                continue
            stages = _inspect_stages(ui, opened)
            if stages is not None:
                return stages
            returned = ui.navigate(lambda frame: _event_back(ui, frame), lambda frame: _quest_visible(ui, frame),
                                   description="返回任务选择页以检查下一个活动")
            frame = _restore_carousel_page(ui, returned, target_x)
        if target_x is None:
            if not (_idle_pages(ui, frame) or ui.find_bright("event_carousel_next", frame, region=CAROUSEL_NEXT)):
                return None
            target_x = _active_page_x(ui, _wait_for_carousel_page(ui))
        visited.append(target_x)
        frame = _carousel_move(ui, target_x, right=True)
        if frame is None:
            return None
    raise BattleError("活动轮播超过可检查页数", status="wrong_scene")


def _stage_tab(ui, frame):
    if event_guide_visible(ui, frame):
        return None
    if _corridor_visible(ui, frame):
        return ui.find_bright("event_stage_tab_active", frame, region=EVENT_TAB)
    tab = story_stage_tab(ui, frame)
    return tab[0] if tab and tab[1] else None


def _stage_tab_button(ui, frame):
    if event_guide_visible(ui, frame):
        return None
    if _corridor_visible(ui, frame):
        return ui.find("event_stage_tab_idle", frame, region=EVENT_TAB)
    tab = story_stage_tab(ui, frame)
    return tab[0] if tab and not tab[1] else None


def _mission_button(ui, frame):
    button = (ui.find_bright("story_event_mission_entry", frame, region=MISSION_ENTRY)
              or ui.find_bright("event_mission_entry", frame, region=MISSION_ENTRY))
    if button or not story_event(ui, frame):
        return button
    # The illustration behind イベントミッション changes with each story event.
    x, y, w, h = MISSION_ENTRY
    text = (frame[y:y + h, x:x + w].min(axis=2) >= 215).astype(np.uint8)
    label = (template("story_event_mission_entry").min(axis=2) >= 215).astype(np.uint8)
    _, score, _, (left, top) = cv2.minMaxLoc(cv2.matchTemplate(text, label, cv2.TM_CCOEFF_NORMED))
    if score >= .77:
        return x + left, y + top, label.shape[1], label.shape[0]
    return None


def _inspect_stages(ui, frame):
    if not (_stage_tab(ui, frame) or _stage_tab_button(ui, frame)):
        try:
            ui.navigate(lambda _: None, lambda frame: _stage_tab(ui, frame) or _stage_tab_button(ui, frame),
                        description="活动关卡入口", timeout=6)
        except BattleError as exc:
            if exc.status == "wrong_scene":
                return None
            raise
    frame = ui.navigate(lambda frame: _stage_tab_button(ui, frame), lambda frame: _stage_tab(ui, frame),
                        description="活动关卡页签", offsets=((0, 0), (-38, 0), (38, 0)))
    if _corridor_visible(ui, frame):
        return frame

    def hard_tab(frame):
        return story_hard_tab(ui, frame) if not event_guide_visible(ui, frame) else None

    try:
        ui.navigate(lambda _: None, hard_tab, description="活动困难难度入口", timeout=8)
    except BattleError as exc:
        if exc.status == "wrong_scene":
            return None
        raise

    def select_hard(frame):
        tab = hard_tab(frame)
        if tab and not tab[1]:
            return tab[0]
        return None

    def hard_stages(frame):
        return hard_tab(frame) and story_hard_evidence(ui, frame)

    ui.navigate(select_hard, lambda frame: (tab := hard_tab(frame)) and tab[1],
                description="活动困难难度", offsets=((0, 0), (-28, 0), (28, 0)))
    try:
        return ui.navigate(lambda _: None, hard_stages, description="活动困难体力关卡", timeout=6)
    except BattleError as exc:
        if exc.status == "wrong_scene":
            return None
        raise


def _stamina_stages(ui, frame, *, allow_normal=False):
    if _stage_tab(ui, frame):
        if _corridor_visible(ui, frame):
            return True
        tab = story_hard_tab(ui, frame)
        return bool(tab and (allow_normal or tab[1]))
    return False


def _event_stamina(ui, frame):
    if story_event(ui, frame):
        # Try the softer strokes first. Some newer panels need the higher white threshold.
        amount = _stamina_amount(frame, STORY_STAMINA, fraction=True, cutoff=.62)
        if amount is not None:
            return amount
        return _stamina_amount(frame, STORY_STAMINA, fraction=True)
    return _stamina_amount(frame, STAMINA, fraction=True)


def _stamina_amount(frame, region, *, fraction=False, cutoff=None):
    value = read_number(frame, region, fraction=fraction, cutoff=cutoff)
    if value is not None:
        return value
    x, y, width, height = region
    _, green, red = cv2.split(frame[y:y + height, x:x + width])
    # Reaching the stamina cap changes the current value from white to yellow.
    yellow_or_white = cv2.cvtColor(np.minimum(green, red), cv2.COLOR_GRAY2BGR)
    return read_number(yellow_or_white, (0, 0, width, height), fraction=fraction,
                       cutoff=.70 if cutoff is None else cutoff)


def _pick_stamina_stage(ui, frame, stamina):
    story = story_event(ui, frame)
    if not story and not _corridor_visible(ui, frame):
        return None
    icon_name, region = (STORY_COST_ICON, STORY_COSTS) if story else ("event_row_stamina", STAGE_COSTS)
    candidates = []
    for icon in _positions(ui, icon_name, frame, region, axis=1):
        x, y, w, h = icon
        if story:
            row = story_hard_row(ui, frame, icon)
            if not row:
                continue
            cleared, click_x, click_y = row
            cost_region = (x + w, y - 3, 1217 - x - w, h + 7)
            cost = read_number(frame, cost_region, min_height=10, cutoff=.62)
            if cost is None:
                cost = read_number(frame, cost_region, min_height=10)
        else:
            blue, green, red = frame[y - 12, x - 8]
            if blue > 95 or green < 140 or red < 210:
                continue
            cleared = bool(ui.find("event_clear", frame, region=(665, y - 72, 118, 38)))
            click_x, click_y = x + w, y - 9
            cost = read_number(frame, (x + w, y - 3, 1217 - x - w, h + 4))
        if cost is None:
            raise _StageCostUnreadable("无法核对活动关卡的体力消耗")
        if 0 < cost <= stamina:
            candidates.append((cleared, click_x, click_y, cost))
    return max(candidates, key=lambda stage: (stage[0], -stage[2] if stage[0] else stage[2]), default=None)


def _reward_visible(ui, frame):
    return ui.find_bright("common_claim_next", frame, region=CLAIM_NEXT, threshold=0.85)


def _detail_visible(ui, frame):
    return ui.find_bright("event_detail_title", frame, region=DETAIL_TITLE)


def _settle_event(ui, previous_stamina):
    def close_result(frame):
        if _reward_visible(ui, frame):
            return REWARD_TAP
        if _detail_visible(ui, frame):
            return ui.find("event_detail_close", frame, region=DETAIL_CLOSE)
        return None

    def spent(frame):
        if not _stamina_stages(ui, frame, allow_normal=True):
            return False
        stamina = _event_stamina(ui, frame)
        return stamina is not None and stamina < previous_stamina

    frame = ui.navigate(close_result, spent, description="活动结果和扣除后的体力", timeout=25)
    # Story sweeps can reset the tab to Normal. Only re-enter Hard for further spending.
    if _event_stamina(ui, frame) and not _stamina_stages(ui, frame):
        frame = _inspect_stages(ui, frame)
        if frame is None:
            raise BattleError("结算后未能重新确认活动困难关卡", status="wrong_scene")
    return frame


def _balances(frame, regions, *, cutoff=0.70):
    before, after = (_stamina_amount(frame, region, cutoff=cutoff) for region in regions)
    if before is not None and after is not None and before > after:
        return before, after
    return None


def _detail_balances(ui, frame, cost):
    if not _detail_visible(ui, frame):
        return None
    if ui.find("event_detail_stamina", frame, region=DETAIL_COST):
        regions, cutoffs = DETAIL_BALANCES, (.70,)
    else:
        regions = story_detail_balance_regions(ui, frame)
        # The middle 2 in 423 loses an edge at the usual thresholds.
        # Normalization can also broaden it. Verify the full debit at each cutoff.
        cutoffs = (.70, .65, .60, .75)
    if regions:
        for cutoff in cutoffs:
            balances = _balances(frame, regions, cutoff=cutoff)
            if balances and balances[0] - balances[1] == cost:
                return balances
    return None


def _skip_visible(ui, frame):
    return ui.find_bright("event_skip_stamina", frame, region=SKIP_PROMPT)


def _skip_offset(ui, frame):
    # With fewer drop bonuses the centred dialog shrinks from both ends.
    # Counts, MAX and balances follow the header; Skip follows the bottom.
    title = _skip_visible(ui, frame)
    if not title:
        return None
    return max(0, title[1] - 84)


def _shift_y(region, offset):
    x, y, w, h = region
    return x, y + offset, w, h


def _skip_counts(ui, frame):
    offset = _skip_offset(ui, frame)
    if offset is None:
        return None
    return _read_skip_counts(ui, frame[offset:])


def _read_skip_counts(ui, frame):
    label = ui.find("event_skip_count_label", frame, region=SKIP_COUNT_LINE)
    if not label:
        return None
    first = label[0] + label[2]
    slash = ui.find("event_skip_count_slash", frame, region=(first, 242, 82, 23), threshold=0.94)
    if not slash or slash[0] <= first:
        return None
    second = slash[0] + slash[2]
    if second >= 756:
        return None
    left, right = (first, 239, slash[0] - first, 24), (second, 242, 756 - second, 22)
    for cutoff in (.75, .60):
        selected = read_number(frame, left, cutoff=cutoff, min_height=9)
        maximum = read_number(frame, right, cutoff=cutoff, min_height=9)
        if selected and maximum and selected <= maximum:
            return selected, maximum
    return None


def _skip_spend(ui, frame, cost):
    offset = _skip_offset(ui, frame)
    if offset is None:
        return None
    frame = frame[offset:]
    counts = _read_skip_counts(ui, frame)
    if not counts or counts[0] != counts[1]:
        return None
    x, y, width, height = SKIP_UNIT_PRICE
    # 单次体力消耗是浅底深字，反色后读取完整数值。
    unit_price = read_number(255 - frame[y:y + height, x:x + width], (0, 0, width, height),
                             min_height=10, cutoff=.70)
    if unit_price != cost:
        return None
    expected_spend = counts[0] * cost
    # 跳过框的大字体需要保留较暗的笔画，任何候选余额均须满足完整扣减公式。
    for cutoff in (0.60, 0.70):
        balance = _balances(frame, SKIP_BALANCES, cutoff=cutoff)
        if balance and balance[0] - balance[1] == expected_spend:
            return counts, balance
    return None


def _yellow_button(ui, name, frame, region):
    box = ui.find(name, frame, region=region)
    if box:
        x, y, width, height = box
        blue, green, red = frame[y + height // 3, x + width // 8]
        if blue < 95 and green >= 140 and red >= 210:
            return box
    return None


def _sweep_stage(ui, cost, *, balances=_detail_balances, label="活动", extra_result=None):
    def open_skip(frame):
        if balances(ui, frame, cost):
            return ui.find_bright("event_detail_skip", frame, region=DETAIL_BUTTONS)
        return None

    def max_button(frame):
        offset = _skip_offset(ui, frame)
        if offset is None:
            return None
        counts = _read_skip_counts(ui, frame[offset:])
        if counts and counts[0] < counts[1]:
            return ui.find_bright("event_skip_max", frame, region=_shift_y(SKIP_MAX, offset))
        return None

    def maximum_selected(frame):
        counts = _skip_counts(ui, frame)
        return counts is not None and counts[0] == counts[1]

    ui.navigate(open_skip, lambda frame: _skip_visible(ui, frame), description=f"{label}体力跳过弹窗",
                offsets=((0, 0), (-34, 0), (34, 0)))
    ui.navigate(max_button, maximum_selected,
                description=f"{label}最大跳过次数", offsets=((0, 0), (-8, 0), (8, 0)))
    frame = ui.navigate(lambda _: None, lambda frame: _skip_spend(ui, frame, cost),
                        description=f"{label}最大跳过次数的体力扣除", timeout=6)
    selected = _skip_spend(ui, frame, cost)

    def confirm(frame):
        current = _skip_spend(ui, frame, cost)
        # 等待期间自然回复 1 点仍是同一笔扣除，余额下降则不重试提交。
        if (selected and current and current[0] == selected[0]
                and 0 <= current[1][0] - selected[1][0] <= 1):
            region = _shift_y(SKIP_CONFIRM, -_skip_offset(ui, frame))
            return (_yellow_button(ui, "event_skip_confirm", frame, region)
                    or story_skip_confirm(ui, frame, region))
        return None

    def settled(frame):
        return _reward_visible(ui, frame) or (extra_result and extra_result(frame))

    ui.navigate(confirm, settled, description=f"{label}扫荡结算", timeout=30, submit=True)


def _run_stage(ui, stage):
    cleared, x, y, cost = stage

    def open_detail(frame):
        if not _stamina_stages(ui, frame):
            return None
        stamina = _event_stamina(ui, frame)
        if stamina is None:
            return None
        try:
            candidate = _pick_stamina_stage(ui, frame, stamina)
        except _StageCostUnreadable:
            # The stage list can remain visible while the detail dialog is opening.
            return None
        if candidate and candidate[0] == cleared and candidate[3] == cost:
            if abs(candidate[1] - x) <= 4 and abs(candidate[2] - y) <= 4:
                return candidate[1], candidate[2], 1, 1
        return None

    frame = ui.navigate(open_detail, lambda frame: _detail_visible(ui, frame),
                        description="活动体力关卡详情", offsets=((0, 0), (-20, 0), (20, 0)))
    selected = _detail_balances(ui, frame, cost)
    if not selected:
        # The title can settle before the balance fields. Re-read without tapping the stage again.
        try:
            frame = ui.navigate(lambda _: None, lambda current: _detail_balances(ui, current, cost),
                                description="活动关卡体力余额", timeout=5)
        except BattleError as exc:
            if exc.status != "wrong_scene":
                raise
            raise BattleError(f"无法确认活动关卡将消耗预期体力（{cost}）", status="blocked") from exc
        selected = _detail_balances(ui, frame, cost)

    def start(frame):
        if _detail_balances(ui, frame, cost) == selected:
            return _yellow_button(ui, "event_detail_start", frame, DETAIL_BUTTONS)
        return None

    if cleared and ui.find_bright("event_detail_skip", frame, region=DETAIL_BUTTONS):
        _sweep_stage(ui, cost)
    else:
        ui.battle(start=start, return_to="event_detail_title")


def _mission_entry(ui, frame):
    if _stamina_stages(ui, frame, allow_normal=True):
        return _mission_button(ui, frame)
    return None


def _mission_close(ui, frame):
    if ui.find_bright("event_mission_title", frame, region=MISSION_TITLE):
        return ui.find("exploration_detail_close", frame, region=MISSION_CLOSE)
    return None


def _mission_tab(frame, name, region):
    x, y, width, height = region
    image = frame[y:y + height, x:x + width, 1]
    anchor = template(name)[:, :, 1]
    # Green text contrast is positive on both the selected and idle tab backgrounds.
    _, score, _, (left, top) = cv2.minMaxLoc(cv2.matchTemplate(image, anchor, cv2.TM_CCOEFF_NORMED))
    if score < .92:
        return None
    h, w = anchor.shape
    x, y = x + left, y + top
    blue, green, red = np.median(frame[y:y + h, x:x + w], axis=(0, 1))
    box = x, y, w, h
    if blue >= 175 and green >= 110 and red <= 70:
        return box, True
    if 85 <= blue <= 125 and 60 <= green <= 100 and 48 <= red <= 90:
        return box, False
    return None


def _mission_panel(ui, frame):
    close = _mission_close(ui, frame)
    if not close:
        return None
    tabs = tuple(_mission_tab(frame, name, region) for name, region, _ in MISSION_TABS)
    if all(tabs) and sum(selected for _, selected in tabs) == 1:
        return close, tabs
    return None


def _mission_controls(ui, frame, index):
    panel = _mission_panel(ui, frame)
    if panel and panel[1][index][1]:
        return _bulk_controls(ui, frame, MISSION_BULK, panel[0])
    return None


def _mission_proof(ui, frame):
    rewards = []
    for box in _positions(ui, "claims_mission_item", frame, MISSION_REWARDS, axis=1, threshold=.88):
        if _gold_button(frame, box):
            y = box[1]
            caption = frame[y - 53:y - 26, 371:830, 1]
            rewards.append((y, (caption < 110).tobytes()))
    return tuple(rewards) or None


def claim_activity_missions(ui):
    if not _stamina_stages(ui, ui.read_scene(), allow_normal=True):
        raise BattleError("活动关卡页未显示，无法核对活动任务入口", status="wrong_scene")
    ui.navigate(lambda frame: _mission_entry(ui, frame), lambda frame: _mission_panel(ui, frame),
                description="活动任务列表", offsets=((0, -28), (0, 0)))
    for index, (_, _, label) in enumerate(MISSION_TABS):
        def tab_button(frame):
            panel = _mission_panel(ui, frame)
            if panel:
                box, selected = panel[1][index]
                if not selected:
                    return box
            return None

        def controls(current_ui, frame):
            return _mission_controls(current_ui, frame, index)

        frame = ui.navigate(tab_button, lambda frame: controls(ui, frame), description=f"活动{label}列表")
        _claim_all(ui, frame, controls, max_claims=16, description=f"活动{label}一括领取",
                   proof=lambda current: _mission_proof(ui, current))
    ui.navigate(lambda frame: _mission_close(ui, frame), lambda frame: _stamina_stages(ui, frame, allow_normal=True),
                description="关闭活动任务后的活动关卡")


def run(ui):
    previous_popup = ui.task_popup_button

    def close_popup(frame):
        if event_guide_visible(ui, frame):
            return event_guide_button(ui, frame) or WAIT_FOR_POPUP
        return previous_popup(frame) if previous_popup else None

    ui.task_popup_button = close_popup
    try:
        frame = _open_battle_event(ui)
        if frame is None:
            return "skipped"
        for _ in range(30):
            stamina = _event_stamina(ui, frame)
            if stamina is None:
                raise BattleError("无法读取活动当前体力")
            stage = _pick_stamina_stage(ui, frame, stamina)
            if stage is None:
                claim_activity_missions(ui)
                return "done"
            _run_stage(ui, stage)
            frame = _settle_event(ui, stamina)
        raise BattleError("活动达到刷取上限，仍有可用关卡")
    finally:
        ui.task_popup_button = previous_popup
