"""The app window's size: it opens at the size the screens were designed for, centered on the main screen,
never bigger than the screen, and can be made bigger but never smaller."""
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
    opts = {"width": size[0], "height": size[1], "min_size": smallest}
    if main is not None:
        opts["screen"] = main
    return opts
