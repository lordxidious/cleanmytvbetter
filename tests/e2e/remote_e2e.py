"""Remote: the live picture shows, the buttons send their keys, and Type On TV sends the text."""
import sys

from e2e_common import check, connect, main, session


def test():
    with session() as (app, page):
        connect(page)
        page.click("[data-nav='remote']")
        page.wait_for_selector("#r-screen img", timeout=15000)
        check(page.get_attribute("#r-screen img", "src").startswith("data:image/png;base64,"), "no picture from the TV")
        for key, code in (("home", 3), ("ok", 23), ("up", 19), ("back", 4), ("volup", 24)):
            page.click("[data-key='%s']" % key)
            page.wait_for_timeout(400)
            check(code in app.tv().get("keys", []), "the %s button did not send key %d" % (key, code))
        page.fill("#r-text", "Hello TV")
        page.click("#b-send")
        page.wait_for_timeout(800)
        check("Hello%sTV" in app.tv().get("typed", []), "Type On TV sent %r" % app.tv().get("typed"))


if __name__ == "__main__":
    sys.exit(main(test))
