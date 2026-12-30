// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// `python scripts/mint_apps.py test clean`: in a made-up home folder with a Trash of its own. Nothing of the user's is touched, no app
// is quit, and nothing shows. With CLEAN_PICTURES=folder the pages are drawn into that folder, to look at.

import AppKit

nonisolated(unsafe) var failed = 0, passed = 0
func check(_ right: Bool, _ words: String, line: Int = #line) {
    if right { passed += 1 } else { failed += 1; print("FAILED line \(line): \(words)") }
}

setvbuf(stdout, nil, _IONBF, 0)
_ = NSApplication.shared
rulesTests()
walkTests()
twinTests()
junkTests()
binTests()
appTests()
MainActor.assumeIsolated {
    memoryTests()
    goneTests()
    modelTests()
    dropTests()
    flowTests()
    pictures()
}
House.sweep()
print("Mint Clean: \(passed) checks passed" + (failed > 0 ? ", \(failed) FAILED" : ""))
exit(failed > 0 ? 1 : 0)
