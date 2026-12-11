"""Handle the Bilibili splash before pcr-script checks for account forms."""

import cv2 as cv
import numpy as np


def bilibili_splash(screenshot):
    if screenshot is None or not screenshot.size:
        return False
    image = cv.resize(screenshot, (160, 90), interpolation=cv.INTER_AREA)
    hue, saturation, value = cv.split(cv.cvtColor(image, cv.COLOR_BGR2HSV))
    white = (saturation < 25) & (value >= 242)
    # A splash is almost entirely white, with only a wide, pale pink wordmark
    # in the center. Reject visible form labels and controls elsewhere.
    if white.mean() < .93 or np.count_nonzero(value < 203) > 12:
        return False
    logo_region = (slice(30, 60), slice(40, 121))
    outside = white.copy()
    outside[logo_region] = True
    if not outside.all():
        return False
    pink = (hue >= 145) & (saturation >= 20) & (saturation <= 155) & (value >= 215)
    ys, xs = np.where(pink[logo_region])
    return xs.size >= 200 and 48 <= np.ptp(xs) <= 79 and 10 <= np.ptp(ys) <= 25


def install_startup_compatibility():
    from pcrscript.tasks.task_home import TaskPageNavigation

    original = TaskPageNavigation.do

    def navigate(action, screenshot, robot):
        if not bilibili_splash(screenshot):
            return original(action, screenshot, robot)
        # The existing startup loop keeps capturing until the game is ready.
        # Do not feed this logo into the upstream credential check.

    TaskPageNavigation.do = navigate
