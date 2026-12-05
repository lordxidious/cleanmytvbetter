"""Setup: the real server answers only with the window's key, and the Setup page reads the tools as installed."""
import json
import sys
import urllib.error
import urllib.request

from e2e_common import check, main, session, text


def test():
    with session() as (app, page):
        req = urllib.request.Request(app.url.split("#")[0] + "api/info", data=b"{}", method="POST")
        try:
            urllib.request.urlopen(req, timeout=10)
            check(False, "an API call without the key was answered")
        except urllib.error.HTTPError as e:
            check(e.code == 403, "an API call without the key got %d, not 403" % e.code)
        page.wait_for_function("document.querySelector('#s-adb').textContent.includes('Installed')")
        check("36.0.0" in text(page, "#s-adb"), "ADB row: " + text(page, "#s-adb"))
        check(text(page, "#s-lists") == "Downloaded", "Tested Lists row: " + text(page, "#s-lists"))
        check(text(page, "#s-claude") == "Only Downloaded If Your TV Has No Tested List", "Claude Code row changed")
        if "Installed" in text(page, "#s-git"):
            check(not page.is_disabled("#n-setup"), "Next stays off with every tool installed")
        info = json.loads(page.evaluate("call('info').then(JSON.stringify)"))
        check(info["version"] == text(page, "#a-link").split()[-1], "the menu's version is not the app's")


if __name__ == "__main__":
    sys.exit(main(test))
