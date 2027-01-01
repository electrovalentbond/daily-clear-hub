"""Recognize the CN limited shop's alternate total in the shop worker."""


def install_shop_compatibility(task_class):
    from pcrscript.tasks.task_shop import BOTTOM, EventScreen, selected_tab, HEADER

    class ShopScreen(EventScreen):
        def find(self, pattern, roi=(0, 0, 960, 540), exact=False):
            item = super().find(pattern, roi, exact)
            if item is not None or roi != BOTTOM or pattern != r"批量购入[\d,]+":
                return item
            limited = super().find("限定", HEADER, exact=True)
            if limited and selected_tab(self, limited):
                return super().find(r"购买(?:\d+|\d{1,3}(?:,\d{3})+)个", (760, 420, 935, 460), exact=True)
            return None

    original_shop = task_class.shop

    def shop(self):
        screen = original_shop(self)
        return ShopScreen(screen.image, screen.items)

    task_class.shop = shop
