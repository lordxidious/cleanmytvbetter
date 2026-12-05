"""App Manager: lists the TV's apps, turns one off and on, and shows a refused one in red."""
import sys

from e2e_common import check, connect, main, session, text


def toggle(page, pkg):
    page.locator(".tg[data-pkg='%s']" % pkg).click()


def test():
    with session() as (app, page):
        connect(page)
        page.click("[data-nav='apps']")
        page.wait_for_selector("#a-list .li")
        n = len(app.tv()["packages"])
        check(text(page, "#a-count").startswith("%d Apps" % n), "App count: " + text(page, "#a-count"))
        page.fill("#a-search", "youtube")
        check(page.locator("#a-list .li").count() == 1, "search did not narrow to YouTube")
        toggle(page, "com.google.android.youtube.tv")
        page.wait_for_function("document.querySelector(\".tg[data-pkg='com.google.android.youtube.tv']\").classList.contains('on') === false")
        check(app.tv()["packages"]["com.google.android.youtube.tv"] != "enabled", "YouTube is still on on the TV")
        check("Turned Off By You" in text(page, "#a-list"), "no Turned Off By You label")
        toggle(page, "com.google.android.youtube.tv")
        page.wait_for_function("document.querySelector(\".tg[data-pkg='com.google.android.youtube.tv']\").classList.contains('on')")
        check(app.tv()["packages"]["com.google.android.youtube.tv"] == "enabled", "YouTube did not come back on")
        page.fill("#a-search", "scast")
        toggle(page, "com.apps.scast")
        page.wait_for_selector("#a-list .r")
        check(text(page, "#a-list .r") == "Could Not Turn Off", "refused app label: " + text(page, "#a-list .r"))
        check(app.tv()["packages"]["com.apps.scast"] == "enabled", "the protected app changed")


if __name__ == "__main__":
    sys.exit(main(test))
