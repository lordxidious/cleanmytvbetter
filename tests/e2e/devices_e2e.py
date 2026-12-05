"""Saved Devices: a cleaned TV is listed, and Check Again turns off an app the TV turned back on."""
import sys

from e2e_common import check, connect, main, session, text, wait_job


def test():
    with session() as (app, page):
        connect(page)
        page.click("#n-connect")
        page.click(".opt[data-k='l:stock']")
        page.click("#n-options")
        page.click("#n-review")
        page.click("#b-start")
        page.wait_for_selector("#k-done", state="visible", timeout=120000)
        off = sorted(p for p, v in app.tv()["packages"].items() if v != "enabled")
        back = off[0]
        app.set_tv(lambda st: st["packages"].__setitem__(back, "enabled"))     # the TV turns one back on
        page.click("[data-nav='devices']")
        page.wait_for_selector("#d-list [data-s]")
        check("Acer AR3-R3" in text(page, "#d-list"), "Saved Devices: " + text(page, "#d-list"))
        page.click("#d-list [data-s]")
        page.click("#b-dcheck")
        wait_job(page, "check")
        check(app.tv()["packages"][back] != "enabled", back + " came back and Check Again left it on")
        check(text(page, "#e-devices") == "", "error shown: " + text(page, "#e-devices"))
        page.wait_for_function("document.querySelector('#d-list').textContent.includes('Turned Off Again')")
        check("1 Came Back · Turned Off Again" in page.text_content("#d-list"), "status: " + page.text_content("#d-list").replace("Acer AR3-R3", "").strip())


if __name__ == "__main__":
    sys.exit(main(test))
