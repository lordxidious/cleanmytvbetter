# CleanYourTVBetter roadmap

## Built, needs a real TV to confirm

Implemented and passing their tests here against a stand-in TV, but not yet run on a real TV or on Windows.

- **Cleaning with a tested list.** Connect, Options, Review, Clean TV and Restore TV. Needs a run on a real Google TV, Android TV and Fire TV.
- **The CleanYourTV launcher.** Install, start, set as Home, check that Home took, roll back if not. Needs the APK built with [2] and a run on a real TV.
- **FLauncher and Projectivy.** The app opens their Google Play page on the TV (me.efesser.flauncher, com.spocky.projengmenu). Needs a look on a real TV.
- **AdGuard Private DNS.** Needs a check on a real TV that ads in streaming apps are blocked.
- **The AI helper.** Claude Code, Codex CLI, OpenCode and Local Model are started with each maker's documented options. None has been run against a TV yet.
- **Real-time Live view.** scrcpy 3.3.4's server streams the TV's screen as H.264, decoded in the window. Needs a run on Windows and a real TV.
- **Volume on boxes.** On a streaming box, Volume and Mute turn on HDMI-CEC volume and send the keys to the TV. Needs a run on a real box and TV.
- **Pairing with a code.** Wireless debugging's 6-digit code. Tested against the stand-in only.
- **The window on Windows.** Its size, dropping APK files on it and Browse need a run on Windows.
- **Weekly Check and Notify Me.** The Windows scheduled task and the Windows notification need a run on Windows.
- **Builder.** Every option was run here on Linux from a fresh copy. Needs a start from build.bat on Windows, including [1] BUILD APP and [2] BUILD LAUNCHER APK.

## Done

- One window with every step: Setup, Connect TV, Options, Review, Clean TV
- Setup installs Git, ADB and the tested lists, with 16-stream downloads and live progress
- Network scan for TVs, the Allow prompt, and a manual address with pairing
- Tested lists for 537 models, with the safety checks of CleanYourTV's disable script
- A backup before the first change, and Restore TV
- Review with every app, sorted into ads, tracking and preinstalled
- Before and after memory of the home screen
- App Manager, Remote with a live picture, Install Apps, Saved Devices
- Profiles, Fire TV detection, Settings, Licenses
- The builder, unit tests and end-to-end tests against a stand-in TV
- Fuzz and mutation tests for every module: every mutant is killed, or proven to change nothing in tests/equivalent_mutants.txt

## Still to build

- Nothing planned beyond confirming the list above on real TVs.

## 1.0.3

- Fuzz and mutation tests for every module: 995 unit tests, and every mutant is killed or proven to change nothing in tests/equivalent_mutants.txt
- Clean TV stops and changes nothing when the TV does not list its turned-on apps, instead of recording every app as already off
- Restore TV stops when the TV does not list its turned-off apps, instead of reporting every app as already restored
- A package listed twice can no longer slip past the safety checks, and a name ending in a new line is refused
- A settings file with a bad options value no longer stops the app from opening
- A bare package line from the TV, or a home screen memory line with only commas, no longer causes an error
- Setup adds Git to PATH even when a longer PATH entry contains its folder name

## 1.0.2

- Connect TV shows how to turn on debugging for Google TV, Android TV or Fire TV first, and scans only after Debugging Is On
- The scan covers every network this PC is on, and finds TVs with Wireless debugging on
- Remote: Volume, Mute and Settings now work. On a TV, Volume and Mute change its volume; on a streaming box (found by its HDMI device type), they go to the TV over HDMI-CEC, which the app turns on. Settings opens the TV's Settings screen
- Remote: real-time Live view, video at up to 60 FPS with scrcpy 3.3.4, in place of a picture every 2 seconds
- Remote: Delete and Clear for text sent with Type On TV
- adb runs in its own folder, so its background server no longer stops the app's folder from being deleted
- Remote: on a streaming box, Volume and Mute hide when the box sees no TV over HDMI-CEC, and otherwise the first press asks Did The Volume Change?; No hides them for that TV
- App Manager and every list: a dark scrollbar, with a gap before the switches
- The window is one fixed size and cannot be made bigger or smaller; the page inside is exactly 960 x 680
- Live view stops when the window closes, so its helper on the TV and its adb end with the app
- adb-trace.txt, live-server.txt and cec.txt in the logs folder, for finding faults on a real TV
- The builder leaves out cryptography and setuptools, which the app never uses, removing four build warnings
- Tests write only to scratch folders, and the Weekly Check test uses a stand-in for Task Scheduler

## 1.0.1

- The builder keeps its menu in one place instead of scrolling, and waits for Enter before going back to it
- Check And Install Requirements updates each row where it is
- Long builder steps show their time running and what they are doing, updated every second
- The app has its own icon

## 1.0.0

- First version.

<p align="center"><picture><source media="(prefers-color-scheme: light)" srcset="assets/guides/roadmap-996-light.svg?v=e2a7e68fa2"><img src="assets/guides/roadmap-996.svg?v=36060ec4a4" alt="Copyright © 2026 David Fisk" width="100%" align="top"></picture></p>
