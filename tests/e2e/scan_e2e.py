"""Connect TV: the debugging steps show first, and Debugging Is On scans and finds a TV with Wireless debugging."""
import sys

from e2e_common import check, main, session, text, tv_state


def test():
    st = tv_state()
    st["mdns"] = ["192.168.77.20:41235"]
    with session(st) as (app, page):
        page.click("#n-setup")
        check(page.is_visible("#c-steps"), "the debugging steps are not shown first")
        check("Turn On USB Debugging" in text(page, "#c-steps"), "Google TV steps: " + text(page, "#c-steps"))
        page.select_option("#c-type", "fire")
        check("Turn On ADB Debugging" in text(page, "#c-steps"), "Fire TV steps: " + text(page, "#c-steps"))
        page.click("#b-ready")
        page.wait_for_function("document.querySelector('#c-net').textContent !== 'Not Scanned Yet'", timeout=90000)
        check("192.168.77.20:41235" in text(page, "#c-found"), "TV Found: " + text(page, "#c-found"))


if __name__ == "__main__":
    sys.exit(main(test))
