---
name: android-overlay-apps
description: "Use when building Android floating-window apps."
version: 0.1.0
author: Михаил С, Hermes Agent
license: MIT
platforms: [linux]
metadata:
  hermes:
    tags: [Android, teleprompter, overlays, APK, emulator]
    related_skills: [test-driven-development, requesting-code-review]
---

# Android floating teleprompter: build and verify

## When to Use

Build or modify Михаил's native Android floating teleprompter or a similar user-started overlay over another camera app. This is not a website, voice tracker, screen reader or video recorder. Project: `/root/Claude/teleprompter-android/`. Determine the actual delivered version from project QA records and dist/; a filename or planned version in this skill is not proof of delivery.

## Existing local build route

Read README.md, QA.md and PARENT_VERIFICATION.json first. They distinguish real build/tests, emulator evidence and physical-device gaps. The project carries its own official JDK17, Gradle8.11.1 and Android SDK35 in `.toolchain/`; `build.sh` sets isolated environment paths and Gradle home. Do not globally install another toolchain or regenerate signing keys casually. Exact archive checksums are in toolchain-checksums.json.

Through `terminal`, use `./build.sh :app:testDebugUnitTest :app:assembleDebug :app:lintDebug` in the project. For a real rerun add `--rerun-tasks`; an UP-TO-DATE task is not new execution. Inspect actual JUnit XML and lint results, not only build exit. Check the delivered APK itself with build-tools apksigner/aapt and SHA256, not merely an earlier intermediate.

## Layout approval and smooth reading

1. **Send the actual layout preview before implementing a changed design.** Keep design PNGs and motion simulations explicitly separate from native runtime screenshots. Once Михаил selects and confirms a preview, implement that selection without reopening the same A/B decision; a later confirmation authorizes continuation, not a duplicate build task.
2. Use the selected **B layout: separate side controls**, below the small reading area high near the camera. Put no title or control bar above the text. Support one, two or three visible lines, with three as the selected default and a following line visible whenever the script has one. Use the smaller preview typography as the implementation starting point (14sp), retaining font-size adjustment.
3. Make **Start** and **Pause** separate, labeled controls with play/pause icons: green Start, amber Pause. Give the **slower/faster −/+** pair a distinct blue treatment; keep reset/back/collapse/close neutral. Do not rely on color alone. Label the upper reset **«Сначала»**: it returns to the beginning and pauses. Draw essential icons as vectors when font glyph support is uncertain.
4. Start every **new reading session at100 words/min**. Pause/resume preserves the speed changed during that session; do not treat resume as a new launch. Keep the editor consistent with this policy: do not show a selectable initial-speed setting and then silently ignore it on launch.
5. Pre-layout the text once for the current width/font, keep wrapping stable, and move one text layer by continuous fractional displacement using display-frame timing. Rebuild layout only when text, width or font changes, not when the current word advances; word-by-word substring replacement causes the rejected jumping letters.
6. After implementation, verify real Android scrolling, pause/resume, speed changes and reset with native runtime evidence. A smooth design MP4 establishes the intended motion, not that the app implements it.

## Architecture and privacy

- Native Java framework UI avoids unrelated AndroidX/Kotlin dependencies for this small offline app.
- Local scripts/settings in private SharedPreferences; no accounts, server, ads or analytics. Do not add INTERNET, CAMERA, RECORD_AUDIO, Accessibility, contacts or broad storage permissions to implement a text overlay.
- Required overlay permission is SYSTEM_ALERT_WINDOW, granted by the user through Settings. Start the foreground overlay service from a visible Activity, with explicit specialUse declaration/subtype and foreground notification on relevant Android versions. Handle denied notification permission without falsely requiring it for overlay permission.
- Use real narrow TYPE_APPLICATION_OVERLAY windows with FLAG_NOT_FOCUSABLE/FLAG_NOT_TOUCH_MODAL, not a transparent full-screen touch interceptor. Verify touches outside the panel reach the camera.
- Collapse pauses; expand does not silently resume. Close/notification Stop removes callbacks, window and foreground service. Do not claim process-death position restoration unless implemented and tested.
- Keep package `dev.smaginlab.teleprompter` and signing identity stable for updates. Current APK is debug-signed for device trial, not a production Play release.

## Procedure

1. Write a failing test for actual engine behavior before implementation. Test null/Unicode-whitespace normalization, speed clamp, elapsed-time advance, pause/resume with fractional position, back/reset, empty/end state and huge elapsed intervals.
2. Run runtime Android checks too: JVM accepting `(?U)` did not imply Android ICU support. The first real launch exposed PatternSyntaxException; the verified implementation uses Character whitespace predicates. Large elapsed-time multiplication also overflowed long before conversion; regression tests must preserve the corrected double arithmetic.
3. Build the native Activity/editor and overlay service using the approved layout and scrolling behavior above. Test one/two/three-line settings, stable wrapping while reading, continuous fractional movement, and the distinct new-session versus resume speed policy. Verify the actual implementation before describing smooth scrolling as delivered; do not add voice following.
4. Use a headless Android emulator with KVM when available. Keep AVD and system images in the project. A 2G user-data partition avoided the default 10G disk requirement. Do not equate a SystemUI emulator issue with an app crash.
5. Install the actual delivered APK and test script persistence after force-stop/relaunch; real Settings permission UI; overlay over the actual camera; play advancing, pause holding, back/reset/speed; drag; collapse/expand; close and notification Stop.
6. Ordinary uiautomator dump did not include the non-focusable overlay; this project has a separate test-only UiAutomation inspector APK. Do not add an Accessibility service to the user app just to make QA easier. Protected permission screens can intentionally hide overlays: test over the camera, not by claiming visibility from a dumpsys listing alone.
7. Read real instrumentation PASS/FAIL text: adb am instrument may exit0 while the custom test reports failure. Preserve logs and actual screenshots. Stop the emulator and hand off or finish tracked processes before the child session exits.
8. Independently verify delivered APK zip/CRC, signature, requested permissions and final build/test output. Read the actual source affected. Preserve the prior binary until a replacement passes. Ship the real APK as a native attachment with a short installation instruction.

## Pitfalls and acceptance

- SDK/emulator success does not establish physical phone, front-camera gaze or real video-recording compatibility. State which Android version was tested and ask for one short device trial before using it for an important take.
- OEM background restrictions, orientation changes, long recordings and permission revocation need their own tests. Do not claim universal Android support from one emulator run.
- Current scripts are deleted with uninstall; no cloud sync/export. Keep this explicit if offering an update/uninstall workflow.
- Prove update safety with a real old-APK → save script via UI → `adb install -r` new APK check on the emulator; a persistence check whose test recreates its own data proves nothing about upgrades.
- Android re-shows the POST_NOTIFICATIONS prompt after a first denial; it covers the Activity and can make `am instrument` hang. Poll for and tap deny in smoke, or `pm grant` in the emulator before instrumentation.
- Rotation removes/re-adds overlay windows asynchronously: poll window counts for a few seconds rather than asserting once. A tall vertical control panel can overlap the reader in landscape; give landscape its own layout and assert non-overlap in smoke.
- `adb shell screenrecord` writes frames only on screen change and the emulator renders in software (~18 fps, gaps up to 200 ms). Measure per-frame text displacement from the video (no line-height jumps, ~0 horizontal shift) and never present it as phone 60 fps proof. At 160 dpi, sub-pixel offsets appear as 1 px steps.
- With `StaticLayout.Builder`, lint flags `Layout.BREAK_STRATEGY_SIMPLE` (WrongConstant); use `LineBreaker.BREAK_STRATEGY_SIMPLE`.
- On API35 Settings the overlay toggle may be exposed as a plain row: tap the «Allow display over other apps» text and confirm with `appops get`. If the test-only inspector reports INSTALL_FAILED_UPDATE_INCOMPATIBLE, uninstall only the inspector package.
- Do not send passwords/signing private keys in chat. A debug key is not a production publishing identity. User-facing app permissions and build-tool networking are different surfaces.

## Verification

A working deliverable requires an actual signed APK, successful build, unit tests, actual Android runtime evidence where available, and clear remaining physical-device limitations. Source files, plausible screenshots or self-reported child success alone are insufficient. The current project contains logs/, screenshots/, QA.md and the parent hash/signature/permission verification for traceable evidence.
