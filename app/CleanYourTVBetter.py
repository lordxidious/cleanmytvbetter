"""CleanYourTVBetter: starts the local server and opens the app window."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from cytb import server  # noqa: E402
from cytb.version import APP_VERSION  # noqa: E402
from cytb.window import SIZE, correction, window_options  # noqa: E402


def main():
    if "--weekly-check" in sys.argv:        # started by the Windows Task Scheduler, no window
        from cytb import schedule
        schedule.weekly_run()
        return
    srv, url = server.start()
    if "--no-window" in sys.argv:           # used by the e2e tests: serve only
        print(url, flush=True)
        srv.serve_forever()
        return
    import webview
    from cytb.live import LIVE
    opts = window_options(webview)
    win = webview.create_window("CleanYourTVBetter " + APP_VERSION, url, **opts)

    def bind(window):
        try:                     # the page inside the fixed window is exactly the designed size
            fixed = correction((opts["width"], opts["height"]),
                               window.evaluate_js("[window.innerWidth, window.innerHeight]"))
            if fixed and (opts["width"], opts["height"]) == SIZE:      # not on a screen too small for it
                window.resize(*fixed)
        except Exception:  # noqa: BLE001 - the window still opens at its set size
            pass
        from webview.dom import DOMEventHandler

        def on_drop(e):
            files = (e.get("dataTransfer") or {}).get("files") or []
            server.Handler.api.queue_apks([f.get("pywebviewFullPath") for f in files if f.get("pywebviewFullPath")])
        window.dom.document.events.dragover += DOMEventHandler(lambda e: None, True, True, debounce=500)
        window.dom.document.events.drop += DOMEventHandler(on_drop, True, True)
    win.events.closed += lambda: LIVE.stop()       # the helper on the TV and its adb end with the window
    webview.start(bind, win)
    LIVE.stop()


if __name__ == "__main__":
    main()
