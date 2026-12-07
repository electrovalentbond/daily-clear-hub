"""Spend existing stamina and collect Mirror Corridor event mission rewards."""

import cv2
import numpy as np

from .claims import _bulk_controls, _claim_all, _gold_button
from .common import ADVENTURES_TITLE, BACK_BUTTON, CLAIM_NEXT, REWARD_TAP, BattleError, template
from .numbers import read_number


EVENT_TITLE = (98, 14, 153, 52)
CAROUSEL = (590, 450, 591, 132)
CAROUSEL_DOTS = (745, 578, 282, 40)
BANNER_DATES = ((598, 554, 80, 25), (905, 554, 80, 25))
CAROUSEL_NEXT = (1180, 480, 65, 65)
CAROUSEL_PREVIOUS = (530, 480, 65, 65)
EVENT_TAB = (871, 76, 182, 43)
STAMINA = (435, 21, 115, 24)
STAGE_COSTS = (1124, 121, 102, 555)
DETAIL_TITLE = (550, 26, 184, 47)
DETAIL_COST = (822, 559, 65, 50)
DETAIL_BUTTONS = (535, 615, 425, 66)
DETAIL_CLOSE = (1185, 17, 49, 61)
DETAIL_BALANCES = ((959, 565, 75, 38), (1146, 567, 67, 33))
SKIP_PROMPT = (370, 73, 540, 56)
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
        if current:
            return current[0] + current[2] // 2
    return None


def _switch_carousel_page(ui, target_x):
    frame = ui.read_scene()
    for _ in range(10):
        source_x = _active_page_x(ui, frame)
        if source_x is None:
            break
        delta = target_x - source_x
        if abs(delta) <= 4:
            return frame
        if delta > 0:
            name, region = "event_carousel_next", CAROUSEL_NEXT
        else:
            name, region = "event_carousel_previous", CAROUSEL_PREVIOUS

        def arrow(frame):
            current_x = _active_page_x(ui, frame)
            if current_x is not None and abs(current_x - source_x) <= 4:
                return ui.find_bright(name, frame, region=region)
            return None

        def moved(frame):
            current_x = _active_page_x(ui, frame)
            return current_x is not None and abs(current_x - source_x) > 4

        frame = ui.navigate(arrow, moved, description="活动轮播下一页", offsets=((0, 0), (0, 8), (0, -8)))
    raise BattleError("无法切换活动轮播页", status="wrong_scene")


def _inspect_banner(ui, find_banner):
    def back(frame):
        if not _quest_visible(ui, frame):
            return ui.find_bright("common_back", frame, region=BACK_BUTTON)
        return None

    frame = ui.navigate(
        lambda frame: find_banner(frame) if _quest_visible(ui, frame) else None,
        lambda frame: _corridor_visible(ui, frame) or back(frame),
        description="活动横幅页面",
        offsets=((0, 0), (18, 0), (-18, 0)),
    )
    if _corridor_visible(ui, frame):
        return True
    ui.navigate(back, lambda frame: _quest_visible(ui, frame), description="任务选择页")
    return False


def _dated_banner(ui, frame, region, target_x):
    if target_x is not None:
        current_x = _active_page_x(ui, frame)
        if current_x is None or abs(current_x - target_x) > 4:
            return None
    date_label = ui.find("event_banner_period", frame, region=region)
    if date_label:
        return date_label[0] + 35, date_label[1] - 83, 130, 53
    return None


def _open_corridor(ui):
    if _corridor_visible(ui, ui.read_scene()):
        return True
    ui.adventures()
    frame = ui.read_scene()
    # 当前镜影回廊横幅可直接定位。若换了新横幅，则用活动页左上角的标题确认。
    def mirror_banner(frame):
        return ui.find("event_banner_mirror", frame, region=CAROUSEL)

    if mirror_banner(frame):
        if _inspect_banner(ui, mirror_banner):
            return True
        frame = ui.read_scene()

    active = ui.find("event_page_active", frame, region=CAROUSEL_DOTS)
    idle = _positions(ui, "event_page_idle", frame, CAROUSEL_DOTS, axis=0)
    dots = [box[0] + box[2] // 2 for box in idle]
    if active:
        dots.insert(0, active[0] + active[2] // 2)
    for target_x in dots or [None]:
        for date_region in BANNER_DATES:
            frame = _switch_carousel_page(ui, target_x) if target_x is not None else ui.read_scene()
            def find_banner(frame):
                return _dated_banner(ui, frame, date_region, target_x)

            if find_banner(frame) and _inspect_banner(ui, find_banner):
                return True
    return False


def _stage_tab(ui, frame):
    if _corridor_visible(ui, frame):
        return ui.find_bright("event_stage_tab_active", frame, region=EVENT_TAB)
    return None


def _open_stages(ui):
    def inactive_tab(frame):
        if _corridor_visible(ui, frame):
            return ui.find("event_stage_tab_idle", frame, region=EVENT_TAB)
        return None

    return ui.navigate(inactive_tab, lambda frame: _stage_tab(ui, frame), description="镜影回廊活动关卡页签",
                       offsets=((0, 0), (-38, 0), (38, 0)))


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
    candidates = []
    for x, y, w, h in _positions(ui, "event_row_stamina", frame, STAGE_COSTS, axis=1):
        blue, green, red = frame[y - 12, x - 8]
        if blue > 95 or green < 140 or red < 210:
            continue
        cost = read_number(frame, (x + w, y - 3, 1217 - x - w, h + 4))
        if cost is None:
            raise BattleError("无法核对镜影回廊关卡的体力消耗")
        if 0 < cost <= stamina:
            clear = ui.find("event_clear", frame, region=(665, y - 72, 118, 38))
            candidates.append((bool(clear), x + w, y - 9, cost))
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
        if not _stage_tab(ui, frame):
            return False
        stamina = _stamina_amount(frame, STAMINA, fraction=True)
        return stamina is not None and stamina < previous_stamina

    return ui.navigate(close_result, spent, description="镜影回廊结果和扣除后的体力", timeout=25)


def _balances(frame, regions, *, cutoff=0.70):
    before, after = (_stamina_amount(frame, region, cutoff=cutoff) for region in regions)
    if before is not None and after is not None and before > after:
        return before, after
    return None


def _detail_balances(ui, frame, cost):
    if not (_detail_visible(ui, frame) and ui.find("event_detail_stamina", frame, region=DETAIL_COST)):
        return None
    balances = _balances(frame, DETAIL_BALANCES)
    if balances and balances[0] - balances[1] == cost:
        return balances
    return None


def _skip_visible(ui, frame):
    return ui.find_bright("event_skip_stamina", frame, region=SKIP_PROMPT)


def _skip_counts(ui, frame):
    if not _skip_visible(ui, frame):
        return None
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
    selected = read_number(frame, (first, 239, slash[0] - first, 24), cutoff=0.75, min_height=9)
    maximum = read_number(frame, (second, 242, 756 - second, 22), cutoff=0.75, min_height=9)
    if selected and maximum and selected <= maximum:
        return selected, maximum
    return None


def _skip_spend(ui, frame, cost):
    counts = _skip_counts(ui, frame)
    if not counts or counts[0] != counts[1]:
        return None
    x, y, width, height = SKIP_UNIT_PRICE
    # 单次体力消耗是浅底深字，反色后读取完整数值。
    unit_price = read_number(255 - frame[y:y + height, x:x + width], (0, 0, width, height), min_height=10)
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


def _sweep_stage(ui, cost):
    def open_skip(frame):
        if _detail_balances(ui, frame, cost):
            return ui.find_bright("event_detail_skip", frame, region=DETAIL_BUTTONS)
        return None

    def max_button(frame):
        counts = _skip_counts(ui, frame)
        if counts and counts[0] < counts[1]:
            return ui.find_bright("event_skip_max", frame, region=SKIP_MAX)
        return None

    def maximum_selected(frame):
        counts = _skip_counts(ui, frame)
        return counts is not None and counts[0] == counts[1]

    ui.navigate(open_skip, lambda frame: _skip_visible(ui, frame), description="镜影回廊体力跳过弹窗",
                offsets=((0, 0), (-34, 0), (34, 0)))
    ui.navigate(max_button, maximum_selected,
                description="镜影回廊最大跳过次数", offsets=((0, 0), (-8, 0), (8, 0)))
    frame = ui.navigate(lambda _: None, lambda frame: _skip_spend(ui, frame, cost),
                        description="镜影回廊最大跳过次数的体力扣除", timeout=6)
    selected = _skip_spend(ui, frame, cost)

    def confirm(frame):
        current = _skip_spend(ui, frame, cost)
        # 等待期间自然回复 1 点仍是同一笔扣除，余额下降则不重试提交。
        if (selected and current and current[0] == selected[0]
                and 0 <= current[1][0] - selected[1][0] <= 1):
            return _yellow_button(ui, "event_skip_confirm", frame, SKIP_CONFIRM)
        return None

    ui.navigate(confirm, lambda frame: _reward_visible(ui, frame), description="镜影回廊扫荡结算",
                timeout=30, submit=True)


def _run_stage(ui, stage):
    cleared, x, y, cost = stage

    def open_detail(frame):
        if not _stage_tab(ui, frame):
            return None
        stamina = _stamina_amount(frame, STAMINA, fraction=True)
        candidate = _pick_stamina_stage(ui, frame, stamina) if stamina is not None else None
        if candidate and candidate[0] == cleared and candidate[3] == cost:
            if abs(candidate[1] - x) <= 4 and abs(candidate[2] - y) <= 4:
                return candidate[1], candidate[2], 1, 1
        return None

    frame = ui.navigate(open_detail, lambda frame: _detail_visible(ui, frame),
                        description="镜影回廊体力关卡详情", offsets=((0, 0), (-20, 0), (20, 0)))
    selected = _detail_balances(ui, frame, cost)
    if not selected:
        raise BattleError("无法确认镜影回廊关卡将消耗预期体力", status="blocked")

    def start(frame):
        if _detail_balances(ui, frame, cost) == selected:
            return _yellow_button(ui, "event_detail_start", frame, DETAIL_BUTTONS)
        return None

    if cleared and ui.find_bright("event_detail_skip", frame, region=DETAIL_BUTTONS):
        _sweep_stage(ui, cost)
    else:
        ui.battle(start=start, return_to="event_detail_title")


def _mission_entry(ui, frame):
    if _stage_tab(ui, frame):
        return ui.find_bright("event_mission_entry", frame, region=MISSION_ENTRY)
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
    if not _stage_tab(ui, ui.read_scene()):
        raise BattleError("镜影回廊关卡页未显示，无法核对活动任务入口", status="wrong_scene")
    ui.navigate(lambda frame: _mission_entry(ui, frame), lambda frame: _mission_panel(ui, frame),
                description="镜影回廊活动任务列表", offsets=((0, -28), (0, 0)))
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

        frame = ui.navigate(tab_button, lambda frame: controls(ui, frame), description=f"镜影回廊{label}列表")
        _claim_all(ui, frame, controls, max_claims=16, description=f"镜影回廊{label}一括领取",
                   proof=lambda current: _mission_proof(ui, current))
    ui.navigate(lambda frame: _mission_close(ui, frame), lambda frame: _stage_tab(ui, frame),
                description="关闭活动任务后的镜影回廊关卡")


def run(ui):  # 只在镜影回廊活动内消耗现有体力并领取任务奖励。
    if not _open_corridor(ui):  # 活动未开放时正常跳过。
        return "skipped"  # 把跳过状态交还给日常调度。
    frame = _open_stages(ui)  # 等待已核对标题的消耗体力关卡页签。
    for _ in range(30):  # 限制界面意外时的循环次数。
        stamina = _stamina_amount(frame, STAMINA, fraction=True)  # 读取体力栏的当前数值。
        if stamina is None:  # 识别失败时退出当前任务。
            raise BattleError("无法读取镜影回廊当前体力")  # 交由日常调度报告错误。
        stage = _pick_stamina_stage(ui, frame, stamina)  # 优先选择可用体力足够的已通关关卡。
        if stage is None:  # 剩余体力不足时仍检查两个活动任务页签的奖励。
            claim_activity_missions(ui)
            return "done"
        _run_stage(ui, stage)  # 对已通关关卡扫荡，或进入普通战斗。
        frame = _settle_event(ui, stamina)  # 验证实际扣除体力后才判断下一轮。
    raise BattleError("镜影回廊达到刷取上限，仍有可用关卡")  # 防止异常情况下持续执行。
