"""The app window's size: one fixed size, the size the screens were designed for, centered on the main screen.
It cannot be made bigger or smaller, and has no Maximize (pywebview's resizable=False: a fixed border, no Maximize
box). The fixed border is thinner than a resizable one, so once the page is open the window is corrected until the
page inside is exactly PAGE."""
PAGE = (960, 680)           # the designed page size: every screen shows whole at this size
FRAME = (16, 39)            # a Windows 11 window's border and title bar around the page
SIZE = (PAGE[0] + FRAME[0], PAGE[1] + FRAME[1])
MIN_SIZE = SIZE
TASKBAR = 48


def fit(screen):
    if not screen or screen[0] <= 0 or screen[1] <= 0:
        return SIZE, MIN_SIZE
    room = (screen[0], max(screen[1] - TASKBAR, 1))
    size = (min(SIZE[0], room[0]), min(SIZE[1], room[1]))
    return size, (min(MIN_SIZE[0], size[0]), min(MIN_SIZE[1], size[1]))


def window_options(webview):
    try:
        main = webview.screens[0]
        screen = (int(main.width), int(main.height))
    except Exception:  # noqa: BLE001 - older pywebview: it centers the window itself
        main, screen = None, None
    size, smallest = fit(screen)
    opts = {"width": size[0], "height": size[1], "resizable": False}
    if main is not None:
        opts["screen"] = main
    return opts


def correction(size, inner):
    """The window size that makes the page inside exactly PAGE, from the page's measured inner size; None if right."""
    try:
        w, h = int(inner[0]), int(inner[1])
    except (TypeError, ValueError, IndexError):
        return None
    if w <= 0 or h <= 0 or (w, h) == PAGE:
        return None
    return size[0] + PAGE[0] - w, size[1] + PAGE[1] - h
