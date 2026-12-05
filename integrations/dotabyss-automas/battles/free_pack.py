"""Claim the daily 0 DMM-point pack using the shop's visible labels."""

import cv2
import numpy as np

from .common import BattleError, template
from .numbers import read_number


SHOP_TAB = (420, 610, 130, 85)
SHOP_ENTRY = (960, 480, 190, 123)
CATALOG_TITLE = (510, 8, 182, 48)
CATEGORY = (20, 92, 190, 518)
DAILY_TAB = (415, 86, 650, 53)
CARDS = (234, 153, 1000, 437)
DIALOG_PRODUCT = (170, 70, 330, 100)
DIALOG_DMM = (658, 572, 63, 27)
DIALOG_POINTS = (722, 572, 89, 28)
DIALOG_AMOUNT = (827, 570, 263, 34)
DIALOG_CANCEL = (425, 610, 225, 68)
DIALOG_PURCHASE = (714, 635, 53, 27)
RECEIPT_TITLE = (505, 60, 267, 216)
RECEIPT_OK = (520, 410, 241, 280)


def _catalog(ui, frame):
    return ui.find("free_pack_catalog_title", frame, region=CATALOG_TITLE)


def _bright_match(ui, name, frame, region, *, threshold=0.90):
    box = ui.find(name, frame, region=region, threshold=threshold)
    if box:
        x, y, width, height = box
        # 避免屏幕变暗后仍识别到浮层后面的选中页签或弹窗标题。
        if np.quantile(frame[y:y + height, x:x + width].min(axis=2), 0.95) >= 200:
            return box
    return None


def _daily_active(ui, frame):
    return _bright_match(ui, "free_pack_daily_active", frame, DAILY_TAB)


def _open_daily_packs(ui):
    ui.home()
    ui.navigate(
        lambda frame: ui.find("free_pack_shop_tab", frame, region=SHOP_TAB) if ui.home_visible(frame) else None,
        lambda frame: _catalog(ui, frame) or ui.find("free_pack_shop_entry", frame, region=SHOP_ENTRY),
        description="商店",
    )
    ui.navigate(
        lambda frame: ui.find("free_pack_shop_entry", frame, region=SHOP_ENTRY),
        lambda frame: _catalog(ui, frame),
        description="商店详情",
    )
    ui.navigate(
        lambda frame: ui.find("free_pack_category_idle", frame, region=CATEGORY) if _catalog(ui, frame) else None,
        lambda frame: _daily_active(ui, frame) or ui.find("free_pack_daily_idle", frame, region=DAILY_TAB),
        description="超值礼包分类",
    )
    return ui.navigate(
        lambda frame: ui.find("free_pack_daily_idle", frame, region=DAILY_TAB) if _catalog(ui, frame) else None,
        lambda frame: _daily_active(ui, frame),
        description="每日礼包页签",
    )


def _remaining(ui, frame, card):
    x, y, _, _ = card
    label = ui.find("free_pack_remaining", frame, region=(x + 147, y + 163, 105, 44), threshold=0.86)
    if not label:
        return None
    left, top, width, _ = label
    return read_number(frame, (left + width + 2, top - 4, 17, 24), cutoff=0.72, min_height=10)


def _free_price_button(ui, frame, card):
    x, y, _, _ = card
    price = ui.find("free_pack_listed_price", frame, region=(x - 18, y + 197, 265, 62), threshold=0.92)
    if price:
        left, top, width, height = price
        # 价格栏为黄底黑字。读取该栏内完整的数字，避免把 500 的最后一位当作零。
        if read_number(255 - frame[top:top + height, left + 122:left + width], (0, 0, width - 122, height),
                       min_height=10) == 0:
            blue, green, red = frame[top + 2, left + 3]
            if blue < 90 and green >= 130 and red >= 210:
                return price
    return None


def _text_mask(image, *, bright):
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    mask = (gray >= 175 if bright else gray <= 135).astype(np.uint8)
    x, y, width, height = cv2.boundingRect(mask)
    if width < 9 or height < 8:
        return None
    trimmed = mask[y:y + height, x:x + width] * 255
    return cv2.resize(trimmed, (120, 30), interpolation=cv2.INTER_LINEAR)


def _label_matches(name, image, *, bright, reference_bright, thickness, threshold):
    label = _text_mask(image, bright=bright)
    if label is None:
        return False
    reference = _text_mask(template(name), bright=reference_bright)
    if thickness > 1:
        reference = cv2.dilate(reference, np.ones((thickness, thickness), np.uint8))
    label = cv2.GaussianBlur(label, (0, 0), 2)
    reference = cv2.GaussianBlur(reference, (0, 0), 2)
    return cv2.matchTemplate(label, reference, cv2.TM_CCOEFF_NORMED)[0, 0] >= threshold


def _confirm_button(frame):
    x, y, width, height = DIALOG_PURCHASE
    label = frame[y:y + height, x:x + width]
    blue, green, red = np.moveaxis(label, -1, 0)
    yellow = (blue < 90) & (green >= 130) & (red >= 210)
    if np.mean(yellow) < 0.52:
        return None
    if _label_matches("free_pack_purchase_label", label, bright=False, reference_bright=True,
                      thickness=1, threshold=0.88):
        return DIALOG_PURCHASE
    return None


def _zero_dmm(frame):
    # 双重核对 DMM ポイント标签，再读取价目栏内从标签到右缘的完整数字。
    for name, region, thickness, threshold in (
        ("free_pack_dmm_letters", DIALOG_DMM, 3, 0.85),
        ("free_pack_dmm_points", DIALOG_POINTS, 4, 0.78),
    ):
        x, y, width, height = region
        if not _label_matches(name, frame[y:y + height, x:x + width], bright=True, reference_bright=False,
                              thickness=thickness, threshold=threshold):
            return False
    return read_number(frame, DIALOG_AMOUNT, min_height=10) == 0


def _confirm_purchase(ui):
    frame = ui.navigate(lambda _: None, _confirm_button, description="商店购买确认窗", timeout=12)
    buy = _confirm_button(frame)
    product = _bright_match(ui, "free_pack_card", frame, DIALOG_PRODUCT, threshold=0.88)
    if buy and product and _zero_dmm(frame):
        ui.click_box(buy)
        return
    cancel = ui.find("free_pack_dialog_cancel", frame, region=DIALOG_CANCEL, threshold=0.87)
    if cancel:
        ui.click_box(cancel)
    raise BattleError("未能核对购买确认中的每日免费礼包和 0 DMM 点数", status="blocked")


def _close_receipt(ui, frame):
    if _bright_match(ui, "free_pack_receipt", frame, RECEIPT_TITLE):
        return ui.find("free_pack_receipt_ok", frame, region=RECEIPT_OK)
    return None


def _claimed_today(ui, frame):
    if _daily_active(ui, frame):
        card = ui.find("free_pack_card", frame, region=CARDS)
        return bool(card and _remaining(ui, frame, card) == 0)
    return False


def run(ui):  # 执行本地领取每日免费礼包。
    frame = _open_daily_packs(ui)  # 从主城进入商店的每日礼包页。
    card = ui.find("free_pack_card", frame, region=CARDS)  # 定位画面中的每日免费礼包商品。
    if not card:  # 未确认目标商品时停止操作。
        raise BattleError("未找到每日免费礼包")  # 将缺失的商品状态报告给调度器。
    remaining = _remaining(ui, frame, card)  # 读取该商品独立的购买次数。
    if remaining == 0:  # 当天的免费次数已经用完。
        return "skipped"  # 重跑时不会再点领取。
    price = _free_price_button(ui, frame, card) if remaining == 1 else None  # 入口同时要求一次免费次数和零点数。
    if not price:  # 无法证实免费时不触碰价格栏。
        raise BattleError("未能核对每日免费礼包剩余次数和 0 DMM 点数", status="blocked")  # 报告无法核对的条件。
    ui.click_box(price)  # 只打开通过两项检查的商品确认窗。
    _confirm_purchase(ui)  # 按下购买前再独立核对弹窗中的商品与零点数。
    ui.navigate(  # 收起领取回执并确认免费次数已经扣除。
        lambda frame: _close_receipt(ui, frame),  # 仅点击已识别的领取回执 OK。
        lambda frame: _claimed_today(ui, frame),  # 剩余次数显示为零才算领取完成。
        description="每日免费礼包领取结果",  # 超时报告需要核对的页面。
        timeout=25,  # 给购买与商店刷新留出时间。
    )  # 结束结算确认。
    return "done"  # 向调度器提交已领取的状态。
