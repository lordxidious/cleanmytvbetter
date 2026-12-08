# Third-party files

The app carries these files from other projects. Run from source, the app reads them from the repository; the
PyInstaller recipe in tools/build.py packs them into the app, at the same folders.

Status: size and SHA-256 were computed from the committed files, December 2026.

## License texts (licenses)

Shown in the app with Licenses, Open License Files.

| File | Size (bytes) | SHA-256 | Upstream project | License | Origin |
|---|---:|---|---|---|---|
| CleanYourTV-MIT.txt | 1259 | `e0941eca3b403700368b495fd9a91af4e15242fabb992ed27af95c0d4cdc6f83` | CleanYourTV | MIT | LICENSE at commit 4f35765: https://github.com/Gathin23/cleanyourtv |
| Fluent-Emoji-MIT.txt | 1528 | `6d0bbe74510aaf65e44a0c3f1761d41dec35fb15e30fa8eb8743e6cc6ab75f65` | Fluent Emoji (in the CleanYourTV launcher) | MIT | launcher/ICONS-LICENSE-FLUENT-EMOJI.txt at commit 4f35765: https://github.com/Gathin23/cleanyourtv |
| Outfit-Font-OFL-1.1.txt | 4389 | `c676351bf8576b9aba743cd5eaa8c0e7ee0d51f805d720447b4df4ddb6a2e416` | Outfit font (in the CleanYourTV launcher) | SIL OFL 1.1 | launcher/FONT-LICENSE-OFL.txt at commit 4f35765: https://github.com/Gathin23/cleanyourtv |
| scrcpy-Apache-2.0.txt | 11387 | `5e6597827749877cca06765747bf29ed9205ed5021c6aec1ad42373711bcda05` | scrcpy 3.3.4 | Apache-2.0 | LICENSE at tag v3.3.4: https://github.com/Genymobile/scrcpy |
| pywebview-BSD-3-Clause.txt | 1518 | `4a988dd3598832cd3653de20dc33cb677d0fb53ab5551c879ca31280ae653675` | pywebview 6.2.1 | BSD-3-Clause | LICENSE in pywebview-6.2.1.tar.gz from PyPI |

## scrcpy's server (platforms/android)

Copied to the TV for Live view on the Remote page, and run there while that page is open.

| File | Size (bytes) | SHA-256 | Upstream project | License | Origin |
|---|---:|---|---|---|---|
| scrcpy-server-v3.3.4 | 90980 | `8588238c9a5a00aa542906b6ec7e6d5541d9ffb9b5d0f6e1bc0e365e2303079e` | scrcpy 3.3.4 | Apache-2.0 | Release asset of v3.3.4: https://github.com/Genymobile/scrcpy/releases/tag/v3.3.4, matching its SHA256SUMS.txt |

## The CleanYourTV launcher (platforms/android)

| File | Upstream project | License | Origin |
|---|---|---|---|
| cleanyourtv-launcher.apk | CleanYourTV launcher (com.gathin.tvhome) | MIT | Built by the builder's [2] BUILD LAUNCHER APK from https://github.com/Gathin23/cleanyourtv at commit 4f3576552871be4485e3e093220687adbc576028 (`launcher/`, `gradlew assembleRelease`) |

The APK is not committed yet. Its size and SHA-256 are added here in the same commit that adds it; the builder
prints the SHA-256 when it builds it.

## Downloaded by the app, not carried

Setup downloads these from their makers when they are missing. They are not part of this repository or the app.

| What | From | License |
|---|---|---|
| Android Platform-Tools (ADB) | Google, platform-tools-latest | Android SDK License |
| Git for Windows | The Git for Windows releases on GitHub, checked against the release's SHA-256 | GPL-2.0 |
| The tested lists | https://github.com/Gathin23/cleanyourtv, copied with Git | MIT |
| Claude Code | Anthropic's download server, checked against its manifest, only when chosen and needed | Anthropic Terms |

<p align="center"><picture><source media="(prefers-color-scheme: light)" srcset="assets/guides/thirdparty-996-light.svg?v=e2a7e68fa2"><img src="assets/guides/thirdparty-996.svg?v=36060ec4a4" alt="Copyright © 2026 David Fisk" width="100%" align="top"></picture></p>
