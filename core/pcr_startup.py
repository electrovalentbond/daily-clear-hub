"""Compatibility for CN master data and the Bilibili startup splash."""

from pathlib import Path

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
    import pcrscript.masterdata as masterdata
    from pcrscript.tasks.task_home import TaskPageNavigation

    # CN 202612311512 rotated identifiers. Keep upstream's schema fingerprint,
    # column type validation and atomic cache replacement intact.
    # Leave later upstream mappings in charge once they replace the old IDs.
    old_abyss = "v1_ce1ee85de1212a3b703dee0a7e3a36d42ed97ef21e5ad915d4016378ae9d5c48"
    if masterdata.schema().get("abyss_schedule", {}).get("table") == old_abyss:
        masterdata.SCHEMA = Path(__file__).with_name("pcr_masterdata_schema.json")
    original = TaskPageNavigation.do

    def navigate(action, screenshot, robot):
        if not bilibili_splash(screenshot):
            return original(action, screenshot, robot)
        # The existing startup loop keeps capturing until the game is ready.
        # Do not feed this logo into the upstream credential check.

    TaskPageNavigation.do = navigate
