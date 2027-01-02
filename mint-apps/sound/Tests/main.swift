// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// `python scripts/mint_apps.py test sound`: nothing plays, no other app is touched and no window shows.

import Foundation

nonisolated(unsafe) var failed = 0, passed = 0
func check(_ right: Bool, _ words: String, line: Int = #line) {
    if right { passed += 1 } else { failed += 1; print("FAILED line \(line): \(words)") }
}

mixTests()
boostTests()
engineTests()
wantTests()
playerTests()
callTests()
siteTests()
lineTests()
meantTests()
MainActor.assumeIsolated { windowTests() }
print("Mint Sound: \(passed) checks passed" + (failed > 0 ? ", \(failed) FAILED" : ""))
exit(failed > 0 ? 1 : 0)
