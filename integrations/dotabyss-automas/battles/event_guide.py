"""Recognize the first-entry Story Event guide and its controls."""


STORY_EVENT_TITLE = (85, 12, 275, 55)
GUIDE_FRAME = (136, 44, 42, 35)
PAGE_INDICATORS = ((598, 617, 25, 27), (627, 617, 25, 27), (657, 617, 25, 27))
NEXT_ARROW = (1137, 289, 95, 97)
CLOSE_BUTTON = (549, 638, 182, 61)


def event_guide_visible(ui, frame):
    """Recognize the panel edge and the Story Event title behind it."""
    return bool(
        ui.find("event_guide_frame", frame, region=GUIDE_FRAME, threshold=.91)
        and ui.find("event_guide_story_title", frame, region=STORY_EVENT_TITLE, threshold=.90)
    )


def event_guide_page(ui, frame):
    if not event_guide_visible(ui, frame):
        return None
    active = [page for page, region in enumerate(PAGE_INDICATORS, 1)
              if ui.find_bright("event_guide_active_page", frame, region=region, threshold=.90, light=210)]
    return active[0] if len(active) == 1 else None


def event_guide_button(ui, frame):
    """Find a verified next or close control for the visible guide page."""
    page = event_guide_page(ui, frame)
    if page in (1, 2):
        return ui.find_bright("event_guide_next", frame, region=NEXT_ARROW, threshold=.86, light=188)
    if page == 3:
        return ui.find_bright("event_guide_close", frame, region=CLOSE_BUTTON, threshold=.90, light=215)
    return None
