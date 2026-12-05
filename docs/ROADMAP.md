# CleanYourTVBetter roadmap

## Built, needs a real TV to confirm

Implemented and passing their tests here against a stand-in TV, but not yet run on a real TV or on Windows.

- **Cleaning with a tested list.** Connect, Options, Review, Clean TV and Restore TV. Needs a run on a real Google TV, Android TV and Fire TV.
- **The CleanYourTV launcher.** Install, start, set as Home, check that Home took, roll back if not. Needs the APK built with [2] and a run on a real TV.
- **FLauncher and Projectivy.** The app opens their Google Play page on the TV (me.efesser.flauncher, com.spocky.projengmenu). Needs a look on a real TV.
- **AdGuard Private DNS.** Needs a check on a real TV that ads in streaming apps are blocked.
- **The AI helper.** Claude Code, Codex CLI, OpenCode and Local Model are started with each maker's documented options. None has been run against a TV yet.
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

## Still to build

- Nothing planned beyond confirming the list above on real TVs.

## 1.0.1

- The builder keeps its menu in one place instead of scrolling, and waits for Enter before going back to it
- Check And Install Requirements updates each row where it is
- Long builder steps show their time running and what they are doing, updated every second
- The app has its own icon

## 1.0.0

- First version.
