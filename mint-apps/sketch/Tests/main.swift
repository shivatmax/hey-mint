// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The checks of Mint Sketch. No window is shown, nothing is heard, and the user's clipboard is not touched.
//   SKETCH_CHECK_PICTURES   a folder for pictures of the windows and of what was made, to look at

import AppKit

setenv("MINT_SKETCH_UNSEEN", "1", 1)
if CommandLine.arguments.contains(StandIn.flag) { StandIn.run() }
if CommandLine.arguments.contains(Sketch.flag) { Studio.run() }                 // (it starts itself, as the real one does)
NSApplication.shared.setActivationPolicy(.prohibited)
MainActor.assumeIsolated {
    Desk.silent = true
    Checks.shapes()
    Checks.times()
    Checks.secrets()
    Checks.files()
    Checks.paper()
    Checks.painting()
    Checks.hand()
    Checks.near()
    Task { @MainActor in
        Checks.now("reading")
        await Checks.reading()
        Checks.now("videos")
        await Checks.videos()
        Checks.now("windows")
        await Checks.windows()
        Checks.now("another app")
        await Checks.otherApp()
        Checks.now("two programs")
        await Checks.programs()
        Checks.now("done")
        Checks.end()
    }
    DispatchQueue.main.asyncAfter(deadline: .now() + 150) { MainActor.assumeIsolated { Checks.that(false, "it takes too long"); Checks.end() } }
}
NSApplication.shared.run()
