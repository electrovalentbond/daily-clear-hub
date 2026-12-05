"""Complete free Interception encounters and an available Great Calamity."""

from time import monotonic, sleep

from .common import BattleError


ENTRY = (897, 158, 144, 48)
TITLE = (100, 13, 149, 44)
SLOTS = ((699, 488), (921, 423), (1141, 361))
DETAIL_BUTTONS = (535, 612, 425, 74)
DETAIL_DROPS = (640, 122, 240, 53)
SPECIAL = (710, 205, 206, 64)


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
                if ui.find("interception_recommended", frame, region=(x - 96, y + 45, 180, 47)):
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
    ui.wait(("interception_details",), region=DETAIL_DROPS)
    frame = ui.capture()
    skip = ui.find("interception_skip", frame, region=DETAIL_BUTTONS) if skip_allowed else None
    if skip:
        ui.click_box(skip)
        ui.wait(("interception_skip_message",), region=(493, 245, 297, 53))
        ui.click_box(ui.wait(("interception_skip_confirm",), region=(633, 452, 228, 76))[1])
        reward = ui.wait(("interception_skip_reward",), timeout=30, region=(535, 630, 210, 88))[1]
        ui.click_box(reward)
        return

    ui.click_box(ui.wait(("interception_sortie",), region=DETAIL_BUTTONS)[1])
    ui.wait(("interception_sortie_message",), region=(590, 330, 210, 53))
    ui.click_box(ui.wait(("interception_sortie_confirm",), region=(680, 424, 125, 78))[1])
    ui.battle(return_to="interception_details")


def run(ui):  # 处理今日的三个普通灾厄和已出现的大灾厄。
    ui.adventures()  # 打开任务选择页。
    ui.click_box(ui.wait(("interception_entry",), region=ENTRY)[1])  # 进入迎击战地图。
    active, special = _available(ui)  # 区分可打目标和需要许可证补充的加号。
    ran = bool(active or special)  # 记录本轮有无可免费处理的目标。
    for _ in SLOTS:  # 按地图上的三个固定位置各处理至多一次。
        if not active:  # 普通灾厄都已击退。
            break  # 继续检查累计进度解锁的大灾厄。
        target = active[0]  # 点击已确认仍有战力标记的目标。
        ui.click(*target)  # 打开当前灾厄的详情。
        _encounter(ui, skip_allowed=True)  # 有跳过按钮时直接领奖，未首通时进入战斗。
        active, special = _available(ui, cleared=target)  # 未击退时结束任务，防止重打。
    if active:  # 防止地图刷新异常时报告完成。
        raise BattleError("迎击战仍有未完成的普通灾厄")  # 交给日常调度显示错误。
    if special:  # 挑战进度条充满后出现在地图上方的大灾厄。
        ui.click_box(special)  # 点击出现场景标识打开详情。
        _encounter(ui, skip_allowed=False)  # 大灾厄只尝试一场，战败时立即报错。
        _available(ui, after_special=True)  # 确认返回地图且大灾厄已消失。
    return "done" if ran else "skipped"  # 没有可用目标时结束本项日常。
