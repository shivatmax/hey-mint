// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The checks of Mint Studio. What needs no video always runs. tests/studio_app.sh also makes real videos and works on them:
//   STUDIO_CHECK_FILMS     the folder with its videos
//   STUDIO_CHECK_PART      "saves", "editor", "looks", "cut", "long", "voice", "booth" or "record"
//   STUDIO_CHECK_PICTURES  where pictures of the windows go (they are never shown)

import AppKit

NSApplication.shared.setActivationPolicy(.prohibited)
MainActor.assumeIsolated {
    let given = ProcessInfo.processInfo.environment
    guard let films = given["STUDIO_CHECK_FILMS"] else {
        Checks.logic()
        Task { @MainActor in await Checks.drops(); Checks.end() }
        return
    }
    let real = Real(films, pictures: given["STUDIO_CHECK_PICTURES"].flatMap { $0.isEmpty ? nil : $0 })
    Task { @MainActor in
        do {
            switch given["STUDIO_CHECK_PART"] ?? "" {
            case "saves": try await real.saves()
            case "editor": try await real.editor()
            case "cut": try await real.cut()
            case "long": try await real.long()
            case "looks": try await real.looks()
            case "record": try await real.record()
            case "booth": try await real.booth()
            case "stand": try await real.stand()
            case "voice": try await real.voice()
            default: Checks.that(false, "which part?")
            }
        } catch { Checks.that(false, "it threw: \(error.localizedDescription)") }
        Checks.end()
    }
}
NSApplication.shared.run()
