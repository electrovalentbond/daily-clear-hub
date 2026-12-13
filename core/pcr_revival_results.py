"""Recognize an activity sweep receipt separately from a spend preview."""

RESULT_BUTTONS = (200, 410, 850, 535)


def sweep_result(screen):
    return bool(
        screen.find(r"(?:一?键)?扫荡结果|扫荡券使用结果|扫荡完成", (240, 0, 720, 90), exact=True)
        or (screen.find(r"扫荡(?:完成|完毕)[!！]?", (320, 130, 640, 254), exact=True)
            and screen.find("合计获得报酬", (245, 220, 480, 320), exact=True))
    )


def sweep_result_button(screen):
    return screen.find("跳过完毕|全部跳过|跳过|确认|确定|关闭|OK", RESULT_BUTTONS, exact=True)
