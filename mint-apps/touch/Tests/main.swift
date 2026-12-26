// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// `python scripts/mint_apps.py test touch`: no trackpad, no sensor, nothing opens, no level changes and no pointer moves.

import Foundation

nonisolated(unsafe) var failed = 0, passed = 0
func check(_ right: Bool, _ words: String, line: Int = #line) {
    if right { passed += 1 } else { failed += 1; print("FAILED line \(line): \(words)") }
}

strokeTests()
clickTests()
MainActor.assumeIsolated { planTests() }
knockTests()
MainActor.assumeIsolated { restTests(); windowTests() }
print("Mint Touch: \(passed) checks passed" + (failed > 0 ? ", \(failed) FAILED" : ""))
exit(failed > 0 ? 1 : 0)
