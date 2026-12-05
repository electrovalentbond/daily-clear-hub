"""Spend existing stamina on Mirror Corridor event stages."""

from time import monotonic, sleep

from .common import CLAIM_NEXT, BattleError
from .numbers import read_number


QUEST_TITLE = (98, 14, 130, 52)
EVENT_TITLE = (98, 14, 153, 52)
CAROUSEL = (590, 450, 591, 132)
CAROUSEL_DOTS = (745, 578, 282, 40)
BANNER_DATES = ((598, 554, 80, 25), (905, 554, 80, 25))
CAROUSEL_NEXT = (1180, 480, 65, 65)
CAROUSEL_PREVIOUS = (530, 480, 65, 65)
EVENT_TAB = (871, 76, 182, 43)
STAMINA = (413, 21, 137, 24)
STAGE_COSTS = (1124, 121, 102, 555)
DETAIL_TITLE = (550, 26, 184, 47)
DETAIL_COST = (822, 559, 65, 50)
DETAIL_BUTTONS = (535, 615, 425, 66)
DETAIL_BALANCES = ((959, 565, 75, 38), (1146, 567, 67, 33))
SKIP_PROMPT = (370, 73, 540, 56)
SKIP_BALANCES = ((595, 342, 79, 34), (763, 342, 81, 34))
SKIP_MAX = (885, 268)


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


def _switch_carousel_page(ui, target_x):
    for _ in range(10):
        frame = ui.capture()
        current = ui.find("event_page_active", frame, region=CAROUSEL_DOTS)
        if current is None:
            break
        delta = target_x - current[0] - current[2] // 2
        if abs(delta) <= 4:
            return frame
        if delta > 0:
            name, region = "event_carousel_next", CAROUSEL_NEXT
        else:
            name, region = "event_carousel_previous", CAROUSEL_PREVIOUS
        ui.click_box(ui.wait((name,), region=region)[1])
    raise BattleError("无法切换活动轮播页")


def _inspect_banner(ui, box):
    ui.click_box(box)
    deadline = monotonic() + 6
    while monotonic() < deadline:
        frame = ui.capture()
        if ui.find("event_header", frame, region=EVENT_TITLE):
            return True
        if ui.close_overlays(frame):
            continue
        if not ui.find("common_adventures", frame, region=QUEST_TITLE):
            back = ui.find("common_back", frame, region=(10, 5, 78, 65))
            if back:
                ui.click_box(back)
                ui.wait(("common_adventures",), region=QUEST_TITLE)
                return False
        sleep(0.25)
    raise BattleError("活动横幅点击后无法确认页面")


def _open_corridor(ui):
    ui.adventures()
    frame = ui.capture()
    # 当前镜影回廊横幅可直接定位。若换了新横幅，则用活动页左上角的标题确认。
    banner = ui.find("event_banner_mirror", frame, region=CAROUSEL)
    if banner:
        if _inspect_banner(ui, banner):
            return True
        frame = ui.capture()

    active = ui.find("event_page_active", frame, region=CAROUSEL_DOTS)
    idle = _positions(ui, "event_page_idle", frame, CAROUSEL_DOTS, axis=0)
    dots = [box[0] + box[2] // 2 for box in idle]
    if active:
        dots.insert(0, active[0] + active[2] // 2)
    for target_x in dots or [None]:
        for date_region in BANNER_DATES:
            frame = _switch_carousel_page(ui, target_x) if target_x is not None else ui.capture()
            date_label = ui.find("event_banner_period", frame, region=date_region)
            if date_label and _inspect_banner(ui, (date_label[0] + 35, date_label[1] - 83, 130, 53)):
                return True
    return False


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
            candidates.append((bool(clear), x + w, y - 9))
    return max(candidates, key=lambda stage: (stage[0], -stage[2] if stage[0] else stage[2]), default=None)


def _settle_event(ui):
    # 批量跳过可能先展示奖励，再退回关卡详情。
    for _ in range(6):
        name, _ = ui.wait(("common_claim_next", "event_detail_title", "event_stage_tab_active"))
        if name == "event_stage_tab_active":
            return
        if name == "common_claim_next":
            ui.click(2, 2)
        else:
            ui.click_box(ui.wait(("event_detail_close",), region=(1185, 17, 49, 61))[1])
    raise BattleError("镜影回廊结算后未返回活动关卡")


def _consumes_stamina(frame, regions):
    before, after = (read_number(frame, region, cutoff=0.70) for region in regions)
    return before is not None and after is not None and before > after


def _run_stage(ui, stage):
    cleared, x, y = stage

    def button(frame):
        if not (ui.find("event_header", frame, region=EVENT_TITLE)
                and ui.find("event_stage_tab_active", frame, region=EVENT_TAB)):
            return None
        stamina = read_number(frame, STAMINA, fraction=True)
        candidate = _pick_stamina_stage(ui, frame, stamina) if stamina is not None else None
        if candidate and candidate[0] == cleared and abs(candidate[1] - x) <= 4 and abs(candidate[2] - y) <= 4:
            return candidate[1], candidate[2], 1, 1
        return None

    ui.navigate(button, lambda frame: ui.find("event_detail_title", frame, region=DETAIL_TITLE),
                description="镜影回廊体力关卡详情")
    ui.wait(("event_detail_stamina",), region=DETAIL_COST)
    frame = ui.capture()
    if not _consumes_stamina(frame, DETAIL_BALANCES):
        raise BattleError("无法确认镜影回廊关卡将消耗现有体力")
    skip = ui.find("event_detail_skip", frame, region=DETAIL_BUTTONS) if cleared else None
    if skip:
        ui.click_box(skip)
        ui.wait(("event_skip_stamina",), region=SKIP_PROMPT)
        # 只在明确显示消耗体力的跳过弹窗点击 MAX 与确认。
        ui.click(*SKIP_MAX)
        _, confirm = ui.wait(("event_skip_confirm",), region=(634, 624, 224, 66))
        frame = ui.capture()
        if not (ui.find("event_skip_stamina", frame, region=SKIP_PROMPT)
                and _consumes_stamina(frame, SKIP_BALANCES)):
            raise BattleError("无法核对镜影回廊批量跳过后的体力余额")
        ui.submit(confirm)
        ui.wait(("common_claim_next",), region=CLAIM_NEXT, timeout=30)
    else:
        ui.submit(ui.wait(("event_detail_start",), region=DETAIL_BUTTONS)[1])
        ui.battle(return_to="event_detail_title")
    _settle_event(ui)


def run(ui):  # 只在镜影回廊活动关卡消耗现有体力。
    if not _open_corridor(ui):  # 活动未开放时正常跳过。
        return "skipped"  # 把跳过状态交还给日常调度。
    tab, box = ui.wait(("event_stage_tab_active", "event_stage_tab_idle"), region=EVENT_TAB)  # 定位消耗体力的活动关卡页签。
    if tab == "event_stage_tab_idle":  # 故事页或 Boss 页打开时先切到活动关卡。
        ui.click_box(box)  # 点击已经识别的页签。
    previous_stamina = None  # 用于核对每轮结束后的体力变化。
    for _ in range(30):  # 限制界面意外时的循环次数。
        ui.wait(("event_stage_tab_active",), region=EVENT_TAB)  # 确认活动关卡页签处于选中状态。
        frame = ui.capture()  # 在同一张截图中读取体力和关卡消耗。
        if ui.find("event_header", frame, region=EVENT_TITLE) is None:  # 每次消耗体力前核对活动类型。
            raise BattleError("镜影回廊活动页面已离开")  # 页面发生意外切换时停止当前任务。
        stamina = read_number(frame, STAMINA, fraction=True)  # 读取体力栏中的当前数值。
        if stamina is None:  # 识别失败时退出当前任务。
            raise BattleError("无法读取镜影回廊当前体力")  # 交由日常调度报告错误。
        if previous_stamina is not None and stamina >= previous_stamina:  # 检查上一轮是否实际消耗体力。
            raise BattleError("镜影回廊结算后体力未减少")  # 防止重复点击状态未变的关卡。
        stage = _pick_stamina_stage(ui, frame, stamina)  # 优先选择可用体力足够的已通关关卡。
        if stage is None:  # 剩余体力无法进入任何可见关卡时结束。
            return "done" if previous_stamina is not None else "skipped"  # 标明本轮是否消耗过体力。
        _run_stage(ui, stage)  # 对已通关关卡扫荡，或进入普通战斗。
        previous_stamina = stamina  # 保存这一轮开始前的体力供下一次核对。
    raise BattleError("镜影回廊达到刷取上限，仍有可用关卡")  # 防止异常情况下持续执行。
