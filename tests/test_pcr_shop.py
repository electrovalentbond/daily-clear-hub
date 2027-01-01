import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from core.pcr_shop import install_shop_compatibility
from tests.test_pcr_campaign_exchange import Screen


class LimitedShopTest(unittest.TestCase):
    def test_only_active_limited_shop_accepts_new_total(self):
        bottom = (645, 413, 930, 465)

        class ShopFrame(Screen):
            def __init__(self, image, items):
                self.image = image
                super().__init__(*items)

        class ShopBuy:
            def shop(self):
                return self.frame

        module = SimpleNamespace(EventScreen=ShopFrame, HEADER=(90, 50, 950, 94), BOTTOM=bottom,
                                 selected_tab=lambda screen, tab: screen.image)
        with patch.dict(sys.modules, {"pcrscript.tasks.task_shop": module}):
            install_shop_compatibility(ShopBuy)
        task = ShopBuy()
        for active, text, y, valid in (
            (True, "购买7,174,000个", 438, True),
            (False, "购买7,174,000个", 438, False),
            (True, "购买7,174,000个", 395, False),
            (True, "购买7,17,000个", 438, False),
            (True, "购买", 438, False),
            (False, "批量购入100", 438, True),
        ):
            with self.subTest(text=text, active=active, y=y):
                task.frame = ShopFrame(active, [("限定", 910, 71), (text, 850, y)])
                self.assertEqual(bool(task.shop().find(r"批量购入[\d,]+", bottom)), valid)
