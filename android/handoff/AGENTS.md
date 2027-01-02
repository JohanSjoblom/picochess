# PicoChess Android – developer handoff for Randy

## 1. Start here

This is Dirk's private development snapshot of the Android test build 0.1.132 (Android versionCode 133, Gradle versionName 0.1.132-session-pause-test), based on Johan Sjöblom's official PicoChess 4.4.1 commit 22952c90f9c893bbf44c055992be5ee399e2a23b. It is not an official release or repository fork. You are welcome to investigate, fix and test it independently; proposed general improvements can later be discussed with Johan.

The companion installation ZIP contains the signed APKs, MAME support and artwork/ROM data. This developer ZIP intentionally contains no personal game history, signing key, device settings, ROM archives, old APKs or build caches. The supplied native ARM64 binaries and staged runtime payload are the actual build inputs, not replacements for the third-party source repositories. The supplied source references and licences identify their origin.

## 2. Give this prompt to your coding AI

Open the extracted project directory, read this file, Original-Port/AGENTS.md and the maintenance/pause/update notes. Inspect the exact existing implementation and the upstream reference before proposing changes. Reuse existing menus, options, engine protocols, settings, icons and mechanisms. Do not invent a parallel implementation or add hardcoded engine exceptions. Keep Android-only changes in this port, not in Johan's source tree. Make a separate Git branch or working copy for every candidate. Reproduce the reported issue first, make the smallest fix that satisfies it, add a focused regression test, and verify the actual UI / device behavior where possible. Distinguish protocol or simulated tests from real board tests; never claim an untested device behavior works. Report the exact changed files, tests run and limitations. Do not install, erase, share or publish anything unless Randy explicitly asks; do not overwrite working app data.


Read the complete START HERE - AI developer guide.md before touching code.
