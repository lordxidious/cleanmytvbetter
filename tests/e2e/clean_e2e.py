"""Connect, Options, Review, Clean TV and Restore TV against the stand-in TV, as the owner does them."""
import sys

from e2e_common import check, connect, main, session, text, wait_job


def test():
    with session() as (app, page):
        connect(page)
        check(text(page, "#c-model") == "Acer AR3-R3", "Brand / Model: " + text(page, "#c-model"))
        page.click("#n-connect")
        page.click(".opt[data-k='l:stock']")              # Keep Stock: the launcher APK is not part of this test
        page.click("#n-options")
        page.wait_for_selector("#p-review.on")
        count = text(page, "#r-count")
        check(count.startswith(str(page.locator("#r-list .cb.on").count()) + " Of"), "Review count: " + count)
        first = page.locator("#r-list .li .pk").first.inner_text()
        page.locator("#r-list .li").first.click()           # untick one app: it must stay on
        page.click("#n-review")
        check(text(page, "#k-method") == "Tested List · Found For This Model", "Cleaning Method: " + text(page, "#k-method"))
        page.click("#b-start")
        page.wait_for_selector("#k-done", state="visible", timeout=120000)
        tv = app.tv()
        off = [p for p, v in tv["packages"].items() if v != "enabled"]
        check(off, "nothing was turned off on the TV")
        check(tv["packages"][first] == "enabled", first + " was unticked but turned off")
        check(tv["packages"]["com.google.android.tvlauncher"] == "enabled", "the home screen was turned off")
        check(tv["packages"]["com.apps.livetv"] == "enabled", "the TV input app was turned off")
        check(tv.get("settings", {}).get("private_dns_mode") == "hostname", "AdGuard Private DNS was not set")
        result = text(page, "#k-result")
        check(result.startswith("%d Turned Off" % len(off)), "Result row %r, TV has %d off" % (result, len(off)))
        check(tv["packages"]["com.android.adservices.api"] == "enabled", "the TV's protected app shows as off")
        check("com.android.adservices.api" in text(page, "#k-failed"), "Failed row: " + text(page, "#k-failed"))
        pct = text(page, "#k-pctf")
        check(pct.endswith("%") and int(pct[:-1]) > 0, "Freed card: " + pct)
        page.click("#b-krestore")
        wait_job(page, "restore")
        tv = app.tv()
        still = [p for p in off if tv["packages"][p] != "enabled"]
        check(not still, "Restore left these off: " + ", ".join(still))


if __name__ == "__main__":
    sys.exit(main(test))
