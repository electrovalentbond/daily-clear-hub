"""Move the pointer away from in-game hover hints before capturing the DMM window."""

from ctypes import byref, wintypes


def park_cursor(hwnd):
    from ctypes import windll

    user32 = windll.user32
    window = wintypes.HWND(hwnd)
    client = wintypes.RECT()
    cursor = wintypes.POINT()
    if not (user32.GetClientRect(window, byref(client))
            and user32.GetCursorPos(byref(cursor))
            and user32.ScreenToClient(window, byref(cursor))):
        return False
    if not (0 <= cursor.x < client.right and 0 <= cursor.y < client.bottom):
        return False

    # Prefer a point just outside the client, usually on the title bar.
    candidates = ((client.right // 2, -8), (-8, client.bottom // 2),
                  (client.right + 8, client.bottom // 2), (client.right // 2, client.bottom + 8))
    for x, y in candidates:
        point = wintypes.POINT(x, y)
        if user32.ClientToScreen(window, byref(point)):
            pixel = wintypes.RECT(point.x, point.y, point.x + 1, point.y + 1)
            if user32.MonitorFromRect(byref(pixel), 0):
                return bool(user32.SetCursorPos(point.x, point.y))

    # A fullscreen client may leave no room around it on any monitor.
    neutral = wintypes.POINT(2, client.bottom // 2)
    if (cursor.x, cursor.y) != (neutral.x, neutral.y) and user32.ClientToScreen(window, byref(neutral)):
        return bool(user32.SetCursorPos(neutral.x, neutral.y))
    return False
