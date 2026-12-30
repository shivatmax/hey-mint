// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// `python scripts/mint_apps.py test keyboard`: nothing plays, no key is listened to and no window shows.

import AppKit

nonisolated(unsafe) var failed = 0, passed = 0
func check(_ right: Bool, _ words: String, line: Int = #line) {
    if right { passed += 1 } else { failed += 1; print("FAILED line \(line): \(words)") }
}

NSApplication.shared.setActivationPolicy(.prohibited)
let place = FileManager.default.temporaryDirectory.appendingPathComponent("keyboard-checks-" + UUID().uuidString)
try! FileManager.default.createDirectory(at: place, withIntermediateDirectories: true)
stateTests()
keyTests()
fingerTests()
wishTests()
mixerTests()
hushTests()
soundTests()
packTests()
MainActor.assumeIsolated { boardTests(); roomTests() }
try? FileManager.default.removeItem(at: place)
print("Mint Keyboard: \(passed) checks passed" + (failed > 0 ? ", \(failed) FAILED" : ""))
exit(failed > 0 ? 1 : 0)
