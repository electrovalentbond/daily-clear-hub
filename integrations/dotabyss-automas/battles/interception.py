"""Complete free Interception encounters and an available Great Calamity."""

from time import monotonic, sleep

from .common import ADVENTURES_TITLE, REWARD_TAP, BattleError


ENTRY = (897, 158, 144, 48)
TITLE = (100, 13, 149, 44)
SLOTS = ((699, 488), (921, 423), (1141, 361))
DETAIL_BUTTONS = (535, 612, 425, 74)
DETAIL_DROPS = (640, 122, 240, 53)
SPECIAL = (710, 205, 206, 64)
SKIP_PROMPT = (493, 245, 297, 53)
SKIP_CONFIRM = (633, 452, 228, 76)
SORTIE_PROMPT = (590, 330, 210, 53)
SORTIE_CONFIRM = (680, 424, 125, 78)
SKIP_REWARD = (535, 630, 210, 88)


def _map_entry(ui, frame):
    if ui.find("common_adventures", frame, region=ADVENTURES_TITLE):
        return ui.find("interception_entry", frame, region=ENTRY)
    return None


def _regular_marker(ui, frame, slot):
    x, y = slot
    return ui.find("interception_recommended", frame, region=(x - 96, y + 45, 180, 47))


def _visible_map(ui, frame):
    return ui.find_bright("interception_title", frame, region=TITLE)


def _visible_detail(ui, frame):
    return ui.find_bright("interception_details", frame, region=DETAIL_DROPS)


def _empty_marker(ui, frame, slot):
    x, y = slot
    return ui.find("interception_empty", frame, region=(x - 36, y - 30, 73, 60))


def _open_detail(ui, slot=None):
    # 普通灾厄的战力标记在名牌左下方，大灾厄有独立的紫色名牌。
    hotspots = ((0, 0), (0, -72), (0, -37)) if slot is None else ((47, -27), (47, -120), (47, 0))

    def button(frame):
        if not _visible_map(ui, frame):
            return None
        if slot is None:
            return ui.find("interception_special", frame, region=SPECIAL)
        return _regular_marker(ui, frame, slot)

    name = "大灾厄详情" if slot is None else "普通灾厄详情"
    ui.navigate(button, lambda frame: _visible_detail(ui, frame),
                description=name, offsets=hotspots)


def _return_to_map(ui):
    def button(frame):
        if ui.find("interception_skip_reward", frame, region=SKIP_REWARD):
            return REWARD_TAP
        if _visible_detail(ui, frame):
            return ui.find("interception_detail_close", frame, region=(1180, 25, 63, 43))
        return None

    ui.navigate(button, lambda frame: _visible_map(ui, frame), description="迎击战地图结算")


def _available(ui, handled):
    deadline = monotonic() + 15
    while monotonic() < deadline:
        frame = ui.capture()
        if ui.close_overlays(frame):
            continue
        if _visible_map(ui, frame):
            active = []
            for slot in SLOTS:
                if slot in handled:
                    continue
                if _regular_marker(ui, frame, slot):
                    active.append(slot)
                elif not _empty_marker(ui, frame, slot):
                    break
            else:
                return active, ui.find("interception_special", frame, region=SPECIAL)
        sleep(0.25)
    raise BattleError("无法确认迎击战的可用目标")


def _encounter(ui, slot=None):
    actions = ("interception_skip", "interception_sortie") if slot is not None else "interception_sortie"
    action, _ = ui.wait(actions, region=DETAIL_BUTTONS)

    def find_button(frame):
        if _visible_detail(ui, frame):
            return ui.find(action, frame, region=DETAIL_BUTTONS)
        return None

    if action == "interception_skip":
        def confirm(frame):
            if ui.find_bright("interception_skip_message", frame, region=SKIP_PROMPT):
                return (ui.find("interception_skip_confirm", frame, region=SKIP_CONFIRM)
                        or ui.find("interception_skip_confirm_alt", frame, region=SKIP_CONFIRM))
            return None

        def settled(frame):
            return (ui.find("interception_skip_reward", frame, region=SKIP_REWARD)
                    or (_visible_map(ui, frame) and _empty_marker(ui, frame, slot)))

        ui.navigate(find_button, confirm, description="迎击战跳过确认")
        ui.navigate(confirm, settled, description="迎击战跳过奖励", timeout=30, submit=True)
    else:
        def sortie(frame):
            if ui.find_bright("interception_sortie_message", frame, region=SORTIE_PROMPT):
                return ui.find("interception_sortie_confirm", frame, region=SORTIE_CONFIRM)
            return None

        ui.navigate(find_button, sortie, description="迎击战出击确认")
        ui.battle(start=sortie, return_to="interception_details")
    _return_to_map(ui)


def run(ui):  # 处理今日的三个普通灾厄和已出现的大灾厄。
    ui.adventures()  # 打开任务选择页。
    ui.navigate(lambda frame: _map_entry(ui, frame),  # 只在任务选择页点击已识别的迎击战入口。
                lambda frame: _visible_map(ui, frame),  # 核对已进入迎击战地图。
                description="迎击战地图")  # 导航没有完成时报告实际停留的步骤。
    handled = set()  # 记录已有明确结算结果的普通目标。
    active, special = _available(ui, handled)  # 区分可打目标和需要许可证补充的加号。
    ran = bool(active or special)  # 记录本轮有无可免费处理的目标。
    for _ in SLOTS:  # 按地图上的三个固定位置各处理至多一次。
        if not active:  # 普通灾厄都已击退。
            break  # 继续检查累计进度解锁的大灾厄。
        target = active[0]  # 点击已确认仍有战力标记的目标。
        _open_detail(ui, target)  # 用地图标记定位灾厄，确认详情已打开。
        _encounter(ui, target)  # 有跳过时优先使用，战败时结束本项任务。
        handled.add(target)  # 以明确的奖励结算为准，避免地图延迟刷新时重复开战。
        active, special = _available(ui, handled)  # 继续识别尚未处理的目标。
    if active:  # 防止地图刷新异常时报告完成。
        raise BattleError("迎击战仍有未完成的普通灾厄")  # 交给日常调度显示错误。
    if special:  # 挑战进度条充满后出现在地图上方的大灾厄。
        _open_detail(ui)  # 根据大灾厄名牌打开详情。
        _encounter(ui)  # 大灾厄只尝试一场，战败时立即报错。
    return "done" if ran else "skipped"  # 没有可用目标时结束本项日常。
