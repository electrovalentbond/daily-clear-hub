"""Dismiss story-event exchange receipts before rechecking the voucher balance."""

EXCHANGE_TITLE = (45, 0, 250, 65)
EXCHANGE_BALANCE = (710, 420, 940, 470)
RECEIPT_BUTTON = (375, 395, 590, 460)
RESULT_TITLE = (230, 0, 730, 200)
RESULT_BUTTON = (280, 350, 680, 520)
RESULT_HEADING = r"获得(?:报酬|道具)?一览|报酬一览|获得报酬|一键交换完毕"
EXCHANGE_PROMPT = r"一键[交兑]换确认|确认[交兑]换|重置(?:报酬|奖池)确认|确认重置|是否重置"


def _exchange_title(screen):
    # RapidOCR read the decorative 兑 as 党 on the reported receipt.
    return screen.find("报酬[交兑党]换", EXCHANGE_TITLE, exact=True)


def _receipt_next(screen):
    if _exchange_title(screen) and not _exchange_prompt(screen):
        return screen.find("前往获得一览", RECEIPT_BUTTON, exact=True)
    return None


def _result_heading(screen):
    return screen.find(RESULT_HEADING, RESULT_TITLE, exact=True)


def _exchange_prompt(screen):
    return screen.find(EXCHANGE_PROMPT, (200, 0, 780, 365)) or screen.find("取消", RESULT_BUTTON, exact=True)


def _result_close(screen):
    if _result_heading(screen) and not _exchange_prompt(screen):
        return screen.find("关闭|确认|确定", RESULT_BUTTON, exact=True)
    return None


def exchange_balance_visible(screen):
    return bool(
        _exchange_title(screen)
        and screen.find("奖励券", EXCHANGE_BALANCE)
        and not _receipt_next(screen)
        and not _result_heading(screen)
        and not _exchange_prompt(screen)
        and not screen.find("确认|确定|关闭|重置报酬", RESULT_BUTTON, exact=True)
    )


def recover_exchange_receipt(task, screen):
    """Advance the observed receipt and let the upstream loop verify the amount."""
    button = _receipt_next(screen)
    if button is None:
        return False

    task.ui.save("exchange_reward_receipt", screen)
    task.ui.click(button)
    closed = set()

    def handle_result(view):
        summary = bool(view.find("一键交换完毕", RESULT_TITLE, exact=True))
        if summary not in closed and (close := _result_close(view)) is not None:
            task.ui.save("exchange_reward_list", view)
            task.ui.click(close)
            closed.add(summary)

    task.ui.wait(exchange_balance_visible, "关闭活动兑换结算并返回奖励券余额", timeout=20, handle=handle_result)
    task.log("已关闭活动兑换结算，回到奖励券余额页面")
    return True


def exchange_navigation_exit(screen):
    """Leave a verified exchange screen when upstream starts by returning home."""
    if _exchange_prompt(screen):
        return None
    button = _receipt_next(screen)
    if button is not None:
        return button
    if screen.find("一键交换完毕", RESULT_TITLE, exact=True):
        return _result_close(screen)
    if _exchange_title(screen):
        return _result_close(screen) or ((32, 30) if exchange_balance_visible(screen) else None)
    return None
