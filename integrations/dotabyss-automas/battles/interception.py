"""Complete free Interception encounters and an available Great Calamity."""

from time import monotonic, sleep

from .common import ADVENTURES_TITLE, BattleError


ENTRY = (897, 158, 144, 48)
TITLE = (100, 13, 149, 44)
SLOTS = ((699, 488), (921, 423), (1141, 361))
DETAIL_BUTTONS = (535, 612, 425, 74)
DETAIL_DROPS = (640, 122, 240, 53)
SPECIAL = (710, 205, 206, 64)
SKIP_PROMPT = (493, 245, 297, 53)
SKIP_CONFIRM = (633, 452, 228, 76)
SORTIE_PROMPT = (590, 330, 210, 53)


def _map_entry(ui, frame):
    if ui.find("common_adventures", frame, region=ADVENTURES_TITLE):
        return ui.find("interception_entry", frame, region=ENTRY)
    return None


def _regular_marker(ui, frame, slot):
    x, y = slot
    return ui.find("interception_recommended", frame, region=(x - 96, y + 45, 180, 47))


def _open_detail(ui, slot=None):
    # 普通灾厄的战力标记在名牌左下方，大灾厄有独立的紫色名牌。
    hotspots = ((0, 0), (0, -72), (0, -37)) if slot is None else ((47, -27), (47, -120), (47, 0))

    def button(frame):
        if not ui.find("interception_title", frame, region=TITLE):
            return None
        if slot is None:
            return ui.find("interception_special", frame, region=SPECIAL)
        return _regular_marker(ui, frame, slot)

    name = "大灾厄详情" if slot is None else "普通灾厄详情"
    ui.navigate(button, lambda frame: ui.find("interception_details", frame, region=DETAIL_DROPS),
                description=name, offsets=hotspots)


def _available(ui, *, cleared=None, after_special=False):
    after_result = cleared is not None or after_special
    deadline = monotonic() + 15
    while monotonic() < deadline:
        frame = ui.capture()
        if ui.close_overlays(frame):
            continue
        if after_result and ui.find("interception_details", frame, region=DETAIL_DROPS):
            close = ui.find("interception_detail_close", frame, region=(1180, 25, 63, 43))
            if close:
                ui.click_box(close)
                continue
        if ui.find("interception_title", frame, region=TITLE):
            active = []
            for x, y in SLOTS:
                if _regular_marker(ui, frame, (x, y)):
                    active.append((x, y))
                elif not ui.find("interception_empty", frame, region=(x - 36, y - 30, 73, 60)):
                    break
            else:
                if cleared not in active:
                    special = ui.find("interception_special", frame, region=SPECIAL)
                    if not (after_special and special):
                        return active, special
        sleep(0.25)
    if after_result:
        raise BattleError("迎击战结算后无法确认目标已击退")
    raise BattleError("无法确认迎击战的可用目标")


def _encounter(ui, *, skip_allowed):
    actions = ("interception_skip", "interception_sortie") if skip_allowed else "interception_sortie"
    action, _ = ui.wait(actions, region=DETAIL_BUTTONS)

    def find_button(frame):
        if ui.find("interception_details", frame, region=DETAIL_DROPS):
            return ui.find(action, frame, region=DETAIL_BUTTONS)
        return None

    if action == "interception_skip":
        ui.navigate(find_button, lambda frame: ui.find("interception_skip_message", frame, region=SKIP_PROMPT),
                    description="迎击战跳过确认")
        _, confirm = ui.wait(("interception_skip_confirm", "interception_skip_confirm_alt"),
                             region=SKIP_CONFIRM)
        ui.submit(confirm)
        reward = ui.wait(("interception_skip_reward",), timeout=30, region=(535, 630, 210, 88))[1]
        ui.click_box(reward)
        return

    ui.navigate(find_button, lambda frame: ui.find("interception_sortie_message", frame, region=SORTIE_PROMPT),
                description="迎击战出击确认")
    ui.submit(ui.wait(("interception_sortie_confirm",), region=(680, 424, 125, 78))[1])
    ui.battle(return_to="interception_details")


def run(ui):  # 处理今日的三个普通灾厄和已出现的大灾厄。
    ui.adventures()  # 打开任务选择页。
    ui.navigate(lambda frame: _map_entry(ui, frame),  # 只在任务选择页点击已识别的迎击战入口。
                lambda frame: ui.find("interception_title", frame, region=TITLE),  # 核对已进入迎击战地图。
                description="迎击战地图")  # 导航没有完成时报告实际停留的步骤。
    active, special = _available(ui)  # 区分可打目标和需要许可证补充的加号。
    ran = bool(active or special)  # 记录本轮有无可免费处理的目标。
    for _ in SLOTS:  # 按地图上的三个固定位置各处理至多一次。
        if not active:  # 普通灾厄都已击退。
            break  # 继续检查累计进度解锁的大灾厄。
        target = active[0]  # 点击已确认仍有战力标记的目标。
        _open_detail(ui, target)  # 用地图标记定位灾厄，确认详情已打开。
        _encounter(ui, skip_allowed=True)  # 等待详情操作按钮，有跳过时优先使用。
        active, special = _available(ui, cleared=target)  # 未击退时结束任务，防止重打。
    if active:  # 防止地图刷新异常时报告完成。
        raise BattleError("迎击战仍有未完成的普通灾厄")  # 交给日常调度显示错误。
    if special:  # 挑战进度条充满后出现在地图上方的大灾厄。
        _open_detail(ui)  # 根据大灾厄名牌打开详情。
        _encounter(ui, skip_allowed=False)  # 大灾厄只尝试一场，战败时立即报错。
        _available(ui, after_special=True)  # 确认返回地图且大灾厄已消失。
    return "done" if ran else "skipped"  # 没有可用目标时结束本项日常。
