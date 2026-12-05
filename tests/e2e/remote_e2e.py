"""Remote: the live picture shows, the buttons send their keys, and Type On TV sends the text."""
import sys

from e2e_common import check, connect, main, session, tv_state


def test():
    with session() as (app, page):
        connect(page)
        page.click("[data-nav='remote']")
        # Real-time Live view: the stream starts, is decoded into the picture, and the caption says 60 FPS.
        page.wait_for_selector("#r-screen canvas", timeout=20000)
        check("60 FPS" in page.inner_text("#r-cap"), "the caption is %r" % page.inner_text("#r-cap"))
        # The whole TV screen fits the picture box (not cropped to one corner).
        fit = page.evaluate("""() => { const b = document.querySelector('#r-screen').getBoundingClientRect(),
            c = document.querySelector('#r-screen canvas').getBoundingClientRect();
            return [Math.round(c.width), Math.round(c.height), Math.round(b.width), Math.round(b.height)]; }""")
        check(fit[0] <= fit[2] and fit[1] <= fit[3], "the live picture is %dx%d in a %dx%d box" % tuple(fit))
        lit = page.evaluate("""() => { const c = document.querySelector('#r-screen canvas');
            const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data; let n = 0;
            for (let i = 0; i < d.length; i += 4) if (d[i] + d[i + 1] + d[i + 2] > 60) n++; return n / (d.length / 4); }""")
        check(lit > 0.3, "the live picture is blank (%.0f%% lit)" % (lit * 100))
        # It keeps moving: 6 looks, one second apart, each different from the last (a freeze would repeat).
        last = page.evaluate("() => document.querySelector('#r-screen canvas').toDataURL()")
        for n in range(6):
            page.wait_for_timeout(1000)
            now = page.evaluate("() => document.querySelector('#r-screen canvas').toDataURL()")
            check(now != last, "the live picture froze after %d s" % (n + 1))
            last = now
        check(app.tv().get("live_started") == 1 and app.tv().get("pushed") == ["/data/local/tmp/cytb-scrcpy-server.jar"],
              "the live view helper was not started once on the TV")
        for key, code in (("home", 3), ("ok", 23), ("up", 19), ("back", 4)):
            page.click("[data-key='%s']" % key)
            page.wait_for_timeout(400)
            check(code in app.tv().get("keys", []), "the %s button did not send key %d" % (key, code))
        page.click("[data-key='volup']")
        page.wait_for_timeout(600)
        check(app.tv().get("volume") == 8, "Volume + left the volume at %s" % app.tv().get("volume"))
        page.click("[data-key='mute']")
        page.wait_for_timeout(600)
        check(app.tv().get("volume") == 0, "Mute left the volume at %s" % app.tv().get("volume"))
        page.click("[data-key='mute']")
        page.wait_for_timeout(600)
        check(app.tv().get("volume") == 8, "Mute again did not bring the volume back")
        page.click("[data-key='settings']")
        page.wait_for_timeout(600)
        check(app.tv().get("opened") == "settings", "Settings did not open the TV's settings")
        page.fill("#r-text", "Hello TV")
        page.click("#b-send")
        page.wait_for_timeout(800)
        check("Hello%sTV" in app.tv().get("typed", []), "Type On TV sent %r" % app.tv().get("typed"))
        page.click("[data-key='delete']")
        page.wait_for_timeout(600)
        check(app.tv()["keys"][-1] == 67, "Delete did not send the delete key")
        page.click("[data-key='clear']")
        page.wait_for_timeout(800)
        check(app.tv()["keys"][-61:] == [123] + [67] * 60, "Clear did not move to the end and delete")
        check(not page.is_visible("#r-ask"), "a TV with Android built in was asked about its volume")
        page.click("[data-nav='apps']")
        for _ in range(40):
            if app.tv().get("live_removed", 0) >= 1:
                break
            page.wait_for_timeout(250)
        check(app.tv().get("live_removed", 0) >= 1, "leaving the Remote page did not stop Live view")


    # A streaming box (onn 4K and the like): volume and mute go to the TV as HDMI-CEC keys, the box's level stays put.
    # The box's own HDMI-CEC report (format from Android 14) decides whether the app must ask.
    tv_seen = ("mDeviceInfos:\n  CEC: logical_address: 0x00 device_type: 0 cec_version: 5 vendor_id: 32768 "
               "display_name: TV power_status: 0 physical_address: 0x0000 port_id: -1\n  Device features: "
               "record_tv_screen: ? set_osd_string: ? deck_control: ? set_audio_rate: ? arc_tx: ? arc_rx: ? "
               "set_audio_volume_level: ? \n")
    box = tv_state(model="onn. 4K Plus Streaming", brand="onn")
    box["props"]["ro.hdmi.device_type"] = "4"
    box["hdmi_report"] = tv_seen
    with session(box) as (app, page):
        connect(page)
        page.click("[data-nav='remote']")
        page.wait_for_selector("#r-screen canvas", timeout=20000)
        check(not page.is_visible("#r-ask"), "Did The Volume Change? showed before any volume press")
        for key, code in (("volup", 24), ("voldown", 25), ("mute", 164)):
            page.click("[data-key='%s']" % key)
            page.wait_for_timeout(600)
            check(app.tv().get("keys", [])[-1:] == [code], "on a box, %s did not send key %d" % (key, code))
        check("volume" not in app.tv(), "on a box, the box's own volume was changed")
        check(app.tv().get("settings", {}).get("hdmi_control_volume_control_enabled") == "1"
              and app.tv().get("cec", {}).get("volume_control_enabled") == "1", "volume over HDMI-CEC was not turned on")
        check(page.is_visible("#r-ask"), "Did The Volume Change? did not show after a volume press")
        page.click("#b-vol-no")
        page.wait_for_timeout(600)
        for key in ("volup", "voldown", "mute"):
            check(not page.is_visible("[data-key='%s']" % key), "%s still shows after No" % key)
        check(not page.is_visible("#r-ask"), "the question stayed after No")
        check(page.is_visible("[data-key='settings']"), "Settings was hidden too")
        page.reload()                                   # the answer is kept for this TV
        page.wait_for_selector("#p-setup.on")
        connect(page)
        page.click("[data-nav='remote']")
        page.wait_for_timeout(1500)
        check(not page.is_visible("[data-key='volup']"), "Volume + came back after the app was opened again")

    # A box that sees no TV over HDMI-CEC (Android 12+ way of reporting a box): Volume and Mute hidden at once.
    box = tv_state(model="onn. 4K Plus Streaming", brand="onn")
    box["props"]["ro.hdmi.cec_device_types"] = "playback_device"
    box["hdmi_report"] = "mDeviceInfos:\n"
    with session(box) as (app, page):
        connect(page)
        page.click("[data-nav='remote']")
        page.wait_for_timeout(1500)
        for key in ("volup", "voldown", "mute"):
            check(not page.is_visible("[data-key='%s']" % key), "%s shows on a box that sees no TV" % key)
        check(page.is_visible("[data-key='home']"), "the other buttons were hidden too")

if __name__ == "__main__":
    sys.exit(main(test))
