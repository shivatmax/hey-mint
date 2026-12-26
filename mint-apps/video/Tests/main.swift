// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The checks of Mint Video. What needs no engine always runs. With the engine it also makes real videos:
//   VIDEO_CHECK_ENGINE   HandBrakeCLI-<version>.dmg, as Engine.swift names it
//   VIDEO_CHECK_VIDEOS   a folder with the videos of tests/video_app.sh
//   VIDEO_CHECK_PICTURES where pictures of the window go (it is never shown)
//   VIDEO_CHECK_EVERY    "kinds", "presets" or "film" instead of the usual run

import AppKit

NSApplication.shared.setActivationPolicy(.prohibited)
MainActor.assumeIsolated {
    Stage.silent = true
    Checks.logic()
    let given = ProcessInfo.processInfo.environment
    guard let image = given["VIDEO_CHECK_ENGINE"], let videos = given["VIDEO_CHECK_VIDEOS"] else { Checks.end() }
    let pictures = given["VIDEO_CHECK_PICTURES"] ?? "", every = given["VIDEO_CHECK_EVERY"] ?? ""
    let real = Real(image, videos, pictures.isEmpty ? nil : pictures)
    DispatchQueue.main.async { MainActor.assumeIsolated { every.isEmpty ? real.start() : every == "film" ? real.film() : real.every(every) } }
}
NSApplication.shared.run()
